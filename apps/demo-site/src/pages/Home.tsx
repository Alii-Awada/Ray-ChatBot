export function HomePage() {
  return (
    <>
      <section className="hero">
        <p className="eyebrow">Wood-fired pizza · Saint-Roch, Québec City</p>
        <h1>Fern &amp; Fire Pizzeria</h1>
        <p className="lead">
          Neapolitan-style pizza from a 450 °C wood-fired oven, 48-hour dough, local cheese and vegetables
          from farms on the Île d'Orléans. Eat in, pick up or have it delivered.
        </p>
        <p>
          <a className="btn" href="/menu">See the menu &amp; order</a>{" "}
          <a className="btn secondary" href="/hours-location">Hours &amp; location</a>
        </p>
      </section>
      <h2>Order online</h2>
      <p>
        Order from our <a href="/menu">menu</a> for <strong>pickup</strong> (ready in about 15 to 20 minutes) or{" "}
        <strong>delivery</strong> in Saint-Roch, Saint-Sauveur, Montcalm and Old Québec (35 to 50 minutes, $4.49,
        free on orders of $50 or more before taxes, $25 minimum). You pay at pickup or at the door. Details:{" "}
        <a href="/ordering">Pickup &amp; delivery</a>.
      </p>
      <div className="cards">
        <div className="card">
          <h3>Open Tuesday to Sunday</h3>
          <p>
            Tuesday to Thursday 11:30 to 21:30, Friday and Saturday 11:30 to 23:00, Sunday 12:00 to 21:00. Closed
            on Mondays.
          </p>
        </div>
        <div className="card">
          <h3>Reservations</h3>
          <p>We take reservations for 2 to 12 people by phone or at the door. Walk-ins are always welcome at the bar.</p>
        </div>
        <div className="card">
          <h3>Dietary needs</h3>
          <p>
            Vegetarian, vegan and gluten-free options are marked on the menu. Gluten-free crust is available on any
            pizza for $4.00.
          </p>
        </div>
      </div>
      <h2>About us</h2>
      <p>
        Fern &amp; Fire opened in 2019 in a former print shop on Rue Saint-Joseph. Our oven was built in Naples and
        burns Québec maple and birch. We make our dough, sauces, desserts and lemonade in house every day.
      </p>
    </>
  );
}
