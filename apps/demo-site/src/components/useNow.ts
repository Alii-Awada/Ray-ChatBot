import { useEffect, useState } from "react";

/** The current time, refreshed every ``everyMs``; null in the prerendered HTML and the first
 * browser render, so time-dependent output (slots, order status) never mismatches on hydration. */
export function useNow(everyMs = 30_000): Date | null {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const timer = setInterval(() => setNow(new Date()), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  return now;
}
