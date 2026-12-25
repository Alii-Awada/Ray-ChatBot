export function DeliverySection() {
  return (
    <>
      <h2>Pickup &amp; delivery</h2>
      <p className="lead">
        Order online from the <a href="/menu">menu</a>: add dishes, open <a href="/order">Your order</a>, choose
        pickup or delivery and confirm. You receive an order number starting with FF- that you can follow on the{" "}
        <a href="/order#track">order tracking</a> page.
      </p>

      <h3>When you can order online</h3>
      <p>
        Online orders are accepted until 30 minutes before closing: Tuesday to Thursday from 11:30 to 21:00, Friday
        and Saturday from 11:30 to 22:30, and Sunday from 12:00 to 20:30. We are closed on Mondays, December 25 and
        January 1. You can also schedule an order for later the same day or for the next 3 days.
      </p>

      <h3>Pickup</h3>
      <p>
        Pickup orders are ready in about 15 to 20 minutes (25 to 35 minutes on Friday and Saturday between 17:00 and
        20:00). Come to the pickup counter beside the oven and give your order number. Pickup is free and has no
        minimum.
      </p>

      <h3>Delivery</h3>
      <p>
        Our own drivers deliver within about 4 km of the restaurant: postal codes starting with G1K, G1N, G1R and G1S
        (Saint-Roch, Saint-Sauveur, Old Québec, Montcalm and Saint-Jean-Baptiste).
      </p>
      <table className="facts-table">
        <tbody>
          <tr><th>Delivery</th><th>Details</th></tr>
          <tr><td>Minimum order</td><td>$25.00 subtotal before taxes</td></tr>
          <tr><td>Delivery fee</td><td>$4.49, free when the subtotal is $50.00 or more</td></tr>
          <tr><td>Estimated time</td><td>35 to 50 minutes (up to 60 minutes on Friday and Saturday evenings)</td></tr>
          <tr><td>Delivery hours</td><td>Same as online ordering hours</td></tr>
        </tbody>
      </table>
      <p>
        Outside our delivery area, choose pickup. We are not on third-party delivery apps. Wine and beer cannot be
        delivered.
      </p>

      <h3>Prices, taxes and tips</h3>
      <p>
        Menu prices are in Canadian dollars and do not include taxes. GST (5%) and QST (9.975%) are added to the food
        and to the delivery fee. Tips are optional: you can add 12%, 15%, 18% or 20% when you order, and all tips are
        shared by the kitchen and the drivers.
      </p>

      <h3>Payment</h3>
      <p>
        You pay when you receive your order. At pickup: Visa, Mastercard, American Express, Interac debit or cash. On
        delivery: card or Interac only, on the driver's terminal (no cash). We do not take payment online. Gift cards
        are accepted in the dining room and at pickup, not on delivery.
      </p>

      <h3>Changing or cancelling an order</h3>
      <p>
        You can cancel an order yourself within 3 minutes of placing it, from the order tracking page. After that,
        your pizza is already being shaped: call us at 418-555-0187 and we will do our best, but an order in the oven
        cannot be changed or cancelled.
      </p>

      <h3>Missing or wrong items, refunds</h3>
      <p>
        If something is missing or wrong, call 418-555-0187 or email hello@fernandfire.example within 12 hours with
        your order number. We remake the dish, refund it to your card or give you a credit for your next order, your
        choice. A late delivery of more than 30 minutes past the estimate gets a free dessert on your next order.
      </p>
    </>
  );
}
