import { useNow } from "../components/useNow";

// [label, weekdays (0 = Sunday), dining room, online orders]
const HOURS: [string, number[], string, string][] = [
  ["Monday", [1], "Closed", "Closed"],
  ["Tuesday to Thursday", [2, 3, 4], "11:30 to 21:30", "11:30 to 21:00"],
  ["Friday and Saturday", [5, 6], "11:30 to 23:00", "11:30 to 22:30"],
  ["Sunday", [0], "12:00 to 21:00", "12:00 to 20:30"],
];

export function HoursSection() {
  const now = useNow(60_000);
  const today = now?.getDay() ?? null; // highlighted after hydration only
  return (
    <>
      <h2>Hours &amp; location</h2>
      <h3>Opening hours</h3>
      <table className="hours">
        <thead>
          <tr><th>Day</th><th>Dining room</th><th>Online orders</th></tr>
        </thead>
        <tbody>
          {HOURS.map(([label, days, room, online]) => (
            <tr key={label} className={today !== null && days.includes(today) ? "today" : undefined}>
              <td>{label}</td><td>{room}</td><td>{online}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        The kitchen takes its last order 30 minutes before closing. Statutory holidays follow the hours of that day of
        the week. We are closed on December 25 and January 1, and close at 20:00 on December 24 and December 31.
      </p>

      <h3>Address</h3>
      <p>512 Rue Saint-Joseph Est, Québec, QC G1K 3B2 (Saint-Roch), between Rue de la Couronne and Rue du Parvis.</p>

      <h3>Getting here</h3>
      <p>
        Bus: Métrobus 800 and 801 stop at Rue de la Couronne, 2 minutes on foot. Bike racks in front of the door.
        Parking: the Saint-Roch municipal garage on Rue de la Couronne is 3 minutes away (paid, open 24 hours); street
        parking is paid and limited to 2 hours. We have no private lot.
      </p>

      <h3>Reservations</h3>
      <p>
        Reservations for 2 to 12 people, by phone at 418-555-0187. We keep the bar (12 seats) and the summer terrace
        for walk-ins. On Friday and Saturday evenings, reserved tables are kept for 15 minutes past the booking time.
        For more than 12 people, see <a href="/info#catering">Events &amp; catering</a>.
      </p>

      <h3>Accessibility</h3>
      <p>
        Step-free entrance on Rue Saint-Joseph, an accessible washroom and high chairs for children. The terrace is
        open from late May to the end of September, weather permitting; dogs are welcome on the terrace (not inside,
        except service animals).
      </p>
    </>
  );
}
