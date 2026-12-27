"""Database engine, session and automatic schema provisioning.

On start-up `create_all()` makes sure that, for the database named in the configuration:
  1. the database itself exists (PostgreSQL: CREATE DATABASE if missing; SQLite: file is created),
  2. every table defined in models.py exists,
  3. every column defined on the models exists on those tables (ALTER TABLE ... ADD COLUMN),
  4. every index defined on the models exists.
Only additive changes are made; nothing is ever dropped or altered destructively.
"""
from contextlib import contextmanager
import logging

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import DeclarativeBase, scoped_session, sessionmaker
from sqlalchemy.pool import NullPool

log = logging.getLogger("app.db")


class Base(DeclarativeBase):
    pass


db_session = scoped_session(sessionmaker(autoflush=False, expire_on_commit=False))
_engine = None


class DatabaseUnavailable(RuntimeError):
    """Raised with a human-readable explanation when the database cannot be reached."""


def safe_url(url) -> str:
    return make_url(url).render_as_string(hide_password=True)


def init_engine(url: str, pool_size: int = 10):
    global _engine
    is_sqlite = url.startswith("sqlite")
    kwargs = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(pool_size=pool_size, max_overflow=pool_size, pool_recycle=1800)
    _engine = create_engine(url, **kwargs)
    if is_sqlite:
        @event.listens_for(_engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    db_session.configure(bind=_engine)
    return _engine


@contextmanager
def single_runner(key: int = 0x46445352):
    """Yields True for exactly one app copy at a time (PostgreSQL advisory lock), so the background
    jobs - report emails, alerts, reminders - run once even when several copies of the app share the
    database (Azure scale-out, a second server). SQLite: always True (one copy per file)."""
    if _engine is None or _engine.dialect.name != "postgresql":
        yield True
        return
    conn = _engine.connect()
    got = False
    try:
        got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar())
        conn.commit()
        yield got
    finally:
        try:
            if got:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                conn.commit()
        finally:
            conn.close()


# --------------------------------------------------------------------------- database
def _is_missing_database(err: Exception) -> bool:
    msg = str(getattr(err, "orig", err)).lower()
    return "does not exist" in msg and "database" in msg


def ensure_database(url: str, auto_create: bool = True) -> bool:
    """Make sure the target database exists. Returns True if it had to be created."""
    u = make_url(url)
    if u.get_backend_name() == "sqlite":
        return False  # SQLite creates the file on first connect
    probe = create_engine(u, poolclass=NullPool)
    try:
        with probe.connect():
            return False
    except OperationalError as err:
        if not _is_missing_database(err):
            raise DatabaseUnavailable(_explain(u, err)) from err
        if not auto_create:
            raise DatabaseUnavailable(
                f"Database '{u.database}' does not exist on {u.host}:{u.port or 5432} "
                "and DB_AUTO_CREATE=0. Create it manually or enable auto-create.") from err
    finally:
        probe.dispose()

    if u.get_backend_name() != "postgresql":
        raise DatabaseUnavailable(f"Database '{u.database}' does not exist; auto-create supports PostgreSQL only.")

    # Connect to a maintenance database and create the target database.
    last_err = None
    for maintenance in ("postgres", "template1"):
        admin = create_engine(u.set(database=maintenance), isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            with admin.connect() as conn:
                exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"),
                                      {"n": u.database}).scalar()
                if not exists:
                    quoted = admin.dialect.identifier_preparer.quote(u.database)
                    conn.execute(text(f"CREATE DATABASE {quoted}"))
                    log.warning("Created PostgreSQL database '%s' on %s:%s", u.database, u.host, u.port or 5432)
                return True
        except ProgrammingError as err:
            raise DatabaseUnavailable(
                f"Database '{u.database}' does not exist and user '{u.username}' is not allowed to create it. "
                f"Create it manually (CREATE DATABASE \"{u.database}\";) or grant CREATEDB to the user.") from err
        except OperationalError as err:
            last_err = err
        finally:
            admin.dispose()
    raise DatabaseUnavailable(_explain(u, last_err)) from last_err


def _explain(u, err) -> str:
    detail = str(getattr(err, "orig", err)).strip().splitlines()[0] if err else "unknown error"
    where = f"{u.get_backend_name()} at {u.host}:{u.port or 5432} as user '{u.username}'"
    hint = "Check DB_HOST / DB_PORT / DB_USER / DB_PASSWORD in backend/.env and that the server is running."
    if "no password supplied" in detail.lower():
        hint = "No password was given. Set DB_PASSWORD in backend/.env."
    elif "password authentication failed" in detail.lower():
        hint = "The username or password is wrong. Update DB_USER / DB_PASSWORD in backend/.env."
    elif "could not connect" in detail.lower() or "connection refused" in detail.lower():
        hint = "The database server is not reachable. Check that PostgreSQL is running and DB_HOST / DB_PORT are correct."
    return f"Cannot connect to {where}: {detail}\n  -> {hint}"


# --------------------------------------------------------------------------- schema
def create_all():
    """Create missing tables, columns and indexes (additive only). Returns a list of changes."""
    from . import models  # noqa: F401  (register models)
    insp = inspect(_engine)
    missing_tables = [t.name for t in Base.metadata.sorted_tables if not insp.has_table(t.name)]
    Base.metadata.create_all(_engine)  # creates missing tables together with their indexes
    created = [f"table {t}" for t in missing_tables]
    created += _add_missing_columns(skip=set(missing_tables))
    created += _add_missing_indexes(skip=set(missing_tables))
    changes = [f"created {c}" for c in created] + _retire_columns()
    for c in changes:
        log.warning("Schema sync: %s", c)
    return changes


def _literal_default(col, dialect):
    arg = col.server_default.arg
    value = arg.text if hasattr(arg, "text") else str(arg)
    try:
        is_bool = col.type.python_type is bool
    except NotImplementedError:
        is_bool = False
    if dialect.name == "postgresql" and is_bool:
        return "TRUE" if value.strip("'").lower() in ("1", "true", "t") else "FALSE"
    return f"'{value}'" if not value.startswith("'") else value


def _add_missing_columns(skip=frozenset()):
    """Add columns that exist on the models but not in the database. A NOT NULL column is added
    as NOT NULL only when it has a server_default (so existing rows get a value)."""
    insp = inspect(_engine)
    q = _engine.dialect.identifier_preparer.quote
    added = []
    with _engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name in skip:
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl = f"ALTER TABLE {q(table.name)} ADD COLUMN {q(col.name)} {col.type.compile(_engine.dialect)}"
                if col.server_default is not None:
                    ddl += f" DEFAULT {_literal_default(col, _engine.dialect)}"
                    if not col.nullable:
                        ddl += " NOT NULL"
                conn.execute(text(ddl))
                added.append(f"column {table.name}.{col.name}")
    return added


# Columns no longer used by the code. They are made optional (PostgreSQL) so new rows can be saved
# without them; their old values are kept. SQLite (tests / scratch) simply drops them.
RETIRED_COLUMNS = {"assets": ("make", "model", "serial_no", "location", "amc_vendor", "amc_expiry", "notes")}


def _retire_columns():
    insp = inspect(_engine)
    q = _engine.dialect.identifier_preparer.quote
    done = []
    with _engine.begin() as conn:
        for table, cols in RETIRED_COLUMNS.items():
            if not insp.has_table(table):
                continue
            existing = {c["name"]: c for c in insp.get_columns(table)}
            for col in cols:
                info = existing.get(col)
                if info is None:
                    continue
                if _engine.dialect.name == "sqlite":
                    conn.execute(text(f"ALTER TABLE {q(table)} DROP COLUMN {q(col)}"))
                    done.append(f"dropped unused column {table}.{col}")
                elif not info.get("nullable", True):
                    conn.execute(text(f"ALTER TABLE {q(table)} ALTER COLUMN {q(col)} DROP NOT NULL"))
                    done.append(f"made unused column {table}.{col} optional")
    return done


def _add_missing_indexes(skip=frozenset()):
    insp = inspect(_engine)
    added = []
    for table in Base.metadata.sorted_tables:
        if table.name in skip:
            continue
        existing = {ix["name"] for ix in insp.get_indexes(table.name)}
        for index in table.indexes:
            if index.name and index.name not in existing:
                index.create(_engine)
                added.append(f"index {index.name}")
    return added


def leftover_links(target_table: str, ids) -> list:
    """Rows in tables left over from features no longer in the app (e.g. the old contracts tables) that point to
    `ids` of `target_table` through a foreign key WITHOUT an ON DELETE rule - they would make the database refuse
    the delete. Returns [(table, rows)]; empty when nothing blocks."""
    ids = [int(i) for i in ids]
    if not ids:
        return []
    conn = db_session.connection()
    insp = inspect(conn)
    q = conn.dialect.identifier_preparer.quote
    known = set(Base.metadata.tables)
    out = []
    for name in insp.get_table_names():
        if name in known:
            continue
        for fk in insp.get_foreign_keys(name):
            rule = str((fk.get("options") or {}).get("ondelete") or "").upper()
            cols = fk["constrained_columns"]
            if fk["referred_table"] != target_table or rule in ("CASCADE", "SET NULL", "SET DEFAULT") or len(cols) != 1:
                continue
            n = db_session.execute(text(f"SELECT COUNT(*) FROM {q(name)} WHERE {q(cols[0])} IN "
                                        f"({', '.join(str(i) for i in ids)})")).scalar()
            if n:
                out.append((name, n))
    return out
