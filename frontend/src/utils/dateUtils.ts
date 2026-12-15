export interface DateWindow {
  id: string;
  label: string;
  dates: string[];
}

const WEEKDAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;
const MONTH_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

const MONTH_LONG = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

export function parseIsoDate(isoDate: string): Date {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

export function formatIsoDate(dateObj: Date): string {
  const y = dateObj.getUTCFullYear();
  const m = String(dateObj.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dateObj.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function enumerateDates(startIso: string, endIso: string): string[] {
  const dates: string[] = [];
  const cursor = parseIsoDate(startIso);
  const end = parseIsoDate(endIso);
  while (cursor <= end) {
    dates.push(formatIsoDate(cursor));
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return dates;
}

export function buildWeekWindows(monthStart: string, monthEnd: string): DateWindow[] {
  const allDates = enumerateDates(monthStart, monthEnd);
  const windows: DateWindow[] = [];
  let bucket: string[] = [];

  for (const iso of allDates) {
    const dt = parseIsoDate(iso);
    bucket.push(iso);
    // Split on Sunday (UTC day 0) or at month end.
    if (dt.getUTCDay() === 0 || iso === monthEnd) {
      windows.push({
        id: `${bucket[0]}_${bucket[bucket.length - 1]}`,
        label: formatRangeLabel(bucket[0], bucket[bucket.length - 1]),
        dates: bucket,
      });
      bucket = [];
    }
  }
  return windows;
}

export function formatRangeLabel(startIso: string, endIso: string): string {
  const s = parseIsoDate(startIso);
  const e = parseIsoDate(endIso);
  const sDay = s.getUTCDate();
  const eDay = e.getUTCDate();
  const monthName = MONTH_LONG[e.getUTCMonth()];
  const year = e.getUTCFullYear();
  if (s.getUTCMonth() === e.getUTCMonth()) {
    return `${sDay}–${eDay} ${monthName} ${year}`;
  }
  return `${sDay} ${MONTH_SHORT[s.getUTCMonth()]} – ${eDay} ${monthName} ${year}`;
}

export function formatDayHeaderParts(isoDate: string): {
  weekday: string;
  dayMonth: string;
} {
  const dt = parseIsoDate(isoDate);
  return {
    weekday: WEEKDAY_SHORT[dt.getUTCDay()],
    dayMonth: `${dt.getUTCDate()} ${MONTH_SHORT[dt.getUTCMonth()]}`,
  };
}

export function formatDisplayDate(isoDate: string): string {
  const dt = parseIsoDate(isoDate);
  return `${WEEKDAY_SHORT[dt.getUTCDay()]} ${dt.getUTCDate()} ${MONTH_SHORT[dt.getUTCMonth()]}`;
}
