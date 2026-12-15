import { BUSINESS } from "../data/business";

export function ContactPage() {
  return (
    <>
      <h1>Contact us</h1>
      <p>
        Phone: {BUSINESS.phone}, answered during opening hours (Tuesday to Thursday 11:30 to 21:30, Friday and Saturday
        11:30 to 23:00, Sunday 12:00 to 21:00).
      </p>
      <p>
        Email: {BUSINESS.email} for questions, feedback and problems with an order. We answer within one business day.
        Include your order number (FF-) for anything about an order.
      </p>
      <p>
        Events and catering: {BUSINESS.eventsEmail}. Jobs: {BUSINESS.jobsEmail}.
      </p>
      <p>
        Address: {BUSINESS.address}. See <a href="/hours-location">Hours &amp; location</a>.
      </p>
    </>
  );
}
