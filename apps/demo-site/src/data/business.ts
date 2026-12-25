/** Every business rule of the pizzeria, in one place. The "Pickup & delivery" and "Hours &
 * location" sections of the Visit & info page (src/sections/) state the same rules in words; that
 * text is what the chatbot reads, so keep both in step. */

export const BUSINESS = {
  name: "Fern & Fire Pizzeria",
  address: "512 Rue Saint-Joseph Est, Québec, QC G1K 3B2",
  phone: "418-555-0187",
  email: "hello@fernandfire.example",
  eventsEmail: "events@fernandfire.example",
  jobsEmail: "jobs@fernandfire.example",
  orderPrefix: "FF-",
  // Online-ordering window per weekday (0 = Sunday), minutes since midnight; null = closed.
  orderHours: [
    [12 * 60, 20 * 60 + 30], // Sunday 12:00–20:30
    null, // Monday closed
    [11 * 60 + 30, 21 * 60], // Tuesday 11:30–21:00
    [11 * 60 + 30, 21 * 60], // Wednesday
    [11 * 60 + 30, 21 * 60], // Thursday
    [11 * 60 + 30, 22 * 60 + 30], // Friday 11:30–22:30
    [11 * 60 + 30, 22 * 60 + 30], // Saturday
  ] as ReadonlyArray<readonly [number, number] | null>,
  closedDates: ["12-25", "01-01"] as readonly string[], // MM-DD
  scheduleDaysAhead: 3,
  slotMinutes: 15,
  leadMinutes: 30,
  gst: 0.05,
  qst: 0.09975,
  tipRates: [0, 0.12, 0.15, 0.18, 0.2],
  defaultTipRate: 0.15,
  delivery: {
    fee: 4.49,
    freeFrom: 50,
    minimum: 25,
    prefixes: ["G1K", "G1N", "G1R", "G1S"] as readonly string[],
    eta: "Delivery in 35 to 50 minutes.",
  },
  pickupEta: "Ready for pickup in about 15 to 20 minutes.",
  cancelWindowMinutes: 3,
  // Status steps: [label, minutes after the kitchen starts]. Step READY_STEP is when the order is
  // ready (pickup) or leaves (delivery); a scheduled order starts that long before its time.
  steps: {
    pickup: [["Received", 0], ["In the oven", 3], ["Ready for pickup", 18], ["Picked up", 90]],
    delivery: [["Received", 0], ["In the oven", 3], ["Out for delivery", 20], ["Delivered", 45]],
  } as Record<"pickup" | "delivery", ReadonlyArray<readonly [string, number]>>,
} as const;

export const READY_STEP = 2;
