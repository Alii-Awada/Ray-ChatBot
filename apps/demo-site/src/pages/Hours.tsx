export function HoursPage() {
  return (
    <>
      <h1>Hours &amp; location</h1>
      <h2>Opening hours</h2>
      <table>
        <tbody>
          <tr><th>Day</th><th>Dining room</th><th>Online orders</th></tr>
          <tr><td>Monday</td><td>Closed</td><td>Closed</td></tr>
          <tr><td>Tuesday to Thursday</td><td>11:30 to 21:30</td><td>11:30 to 21:00</td></tr>
          <tr><td>Friday and Saturday</td><td>11:30 to 23:00</td><td>11:30 to 22:30</td></tr>
          <tr><td>Sunday</td><td>12:00 to 21:00</td><td>12:00 to 20:30</td></tr>
        </tbody>
      </table>
      <p>
        The kitchen takes its last order 30 minutes before closing. Statutory holidays follow the hours of that day of
        the week. We are closed on December 25 and January 1, and close at 20:00 on December 24 and December 31.
      </p>

      <h2>Address</h2>
      <p>512 Rue Saint-Joseph Est, Québec, QC G1K 3B2 (Saint-Roch), between Rue de la Couronne and Rue du Parvis.</p>

      <h2>Getting here</h2>
      <p>
        Bus: Métrobus 800 and 801 stop at Rue de la Couronne, 2 minutes on foot. Bike racks in front of the door.
        Parking: the Saint-Roch municipal garage on Rue de la Couronne is 3 minutes away (paid, open 24 hours); street
        parking is paid and limited to 2 hours. We have no private lot.
      </p>

      <h2>Reservations</h2>
      <p>
        Reservations for 2 to 12 people, by phone at 418-555-0187. We keep the bar (12 seats) and the summer terrace
        for walk-ins. On Friday and Saturday evenings, reserved tables are kept for 15 minutes past the booking time.
        For more than 12 people, see <a href="/catering">Events &amp; catering</a>.
      </p>

      <h2>Accessibility</h2>
      <p>
        Step-free entrance on Rue Saint-Joseph, an accessible washroom and high chairs for children. The terrace is
        open from late May to the end of September, weather permitting; dogs are welcome on the terrace (not inside,
        except service animals).
      </p>
    </>
  );
}
