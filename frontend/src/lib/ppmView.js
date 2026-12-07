import { PHONE_QUERY } from './usePhone'

/**
 * The view PPM schedules opens on when the address names none: the Year planner on full-size screens,
 * the Schedule list on phones (the phone version is kept as it was).
 */
export const defaultScheduleView = (phone = !!window.matchMedia?.(PHONE_QUERY).matches) => (phone ? 'list' : 'planner')
