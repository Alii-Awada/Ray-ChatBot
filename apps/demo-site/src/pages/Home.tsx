import { BUSINESS } from "../data/business";
import { findProduct, TAG_INFO } from "../data/menu";
import { money } from "../store/rules";
import { useDispatch } from "../store/useOrderStore";

const FAVOURITES = ["margherita", "diavola", "fig-prosciutto", "green-garden"];

/** A favourite on the home page. Its button has no data-id/data-name/data-price on purpose: the
 * crawler takes products from the menu page only, so the catalog has one row per product. */
function Favourite({ id }: { id: string }) {
  const dispatch = useDispatch();
  const item = findProduct(id);
  if (!item) return null;
  return (
    <article className="item">
      <div className="item-head">
        <h3 className="item-name">{item.name}</h3>
        <p className="item-price">{money(item.price)}</p>
      </div>
      <p className="item-desc">{item.desc}</p>
      <div className="item-foot">
        <span className="tags">
          {item.tags.map((t) => (
            <span key={t} className={TAG_INFO[t].className} title={TAG_INFO[t].title}>
              {TAG_INFO[t].title}
            </span>
          ))}
        </span>
        <button
          className="btn sm"
          type="button"
          onClick={() => dispatch({ type: "cart/add", line: { id: item.id, name: item.name, price: item.price } })}
        >
          Add to order
        </button>
      </div>
    </article>
  );
}

function PizzaArt() {
  return (
    <svg viewBox="0 0 200 200" role="img" aria-label="A wood-fired pizza">
      <circle cx="100" cy="100" r="92" fill="#C98B4B" />
      <circle cx="100" cy="100" r="78" fill="#B8361A" />
      <g fill="#F4E9D2">
        <circle cx="72" cy="78" r="15" />
        <circle cx="126" cy="70" r="13" />
        <circle cx="132" cy="124" r="16" />
        <circle cx="78" cy="130" r="14" />
        <circle cx="102" cy="102" r="11" />
      </g>
      <g fill="#2F5D3A">
        <ellipse cx="90" cy="70" rx="9" ry="5" transform="rotate(-30 90 70)" />
        <ellipse cx="118" cy="100" rx="9" ry="5" transform="rotate(40 118 100)" />
        <ellipse cx="96" cy="136" rx="9" ry="5" transform="rotate(-10 96 136)" />
        <ellipse cx="62" cy="104" rx="8" ry="4.5" transform="rotate(70 62 104)" />
        <ellipse cx="144" cy="94" rx="8" ry="4.5" transform="rotate(15 144 94)" />
      </g>
      <g fill="#3a2a1d" opacity=".35">
        <circle cx="40" cy="70" r="5" />
        <circle cx="160" cy="140" r="6" />
        <circle cx="150" cy="50" r="4" />
        <circle cx="52" cy="150" r="4" />
      </g>
    </svg>
  );
}

export function HomePage() {
  const d = BUSINESS.delivery;
  return (
    <>
      <section className="hero">
        <div>
          <span className="eyebrow">Wood-fired pizza · Saint-Roch, Québec City</span>
          <h1>
            Wood-fired pizza, <em>ready in 20.</em>
          </h1>
          <p className="lead">
            Fern &amp; Fire Pizzeria: Neapolitan-style pizza from a 450 °C wood-fired oven, 48-hour dough, local cheese
            and vegetables from farms on the Île d'Orléans. Eat in, pick up or have it delivered.
          </p>
          <div className="actions">
            <a className="btn accent lg" href="/menu">
              Order now
            </a>
            <a className="btn ghost lg" href="/info">
              Hours &amp; location
            </a>
          </div>
          <p className="facts">
            <span>
              <strong>Pickup</strong> in about 15 to 20 min
            </span>
            <span>
              <strong>Delivery</strong> {money(d.fee)}, free from {money(d.freeFrom)}
            </span>
            <span>
              <strong>Closed</strong> Mondays
            </span>
          </p>
        </div>
        <div className="hero-art">
          <PizzaArt />
        </div>
      </section>

      <section className="block" aria-labelledby="favourites">
        <div className="section-head">
          <h2 id="favourites">House favourites</h2>
          <a href="/menu">See the full menu →</a>
        </div>
        <div className="menu-list">
          {FAVOURITES.map((id) => (
            <Favourite key={id} id={id} />
          ))}
        </div>
      </section>

      <section className="block" aria-labelledby="order-online">
        <h2 id="order-online">Order online</h2>
        <p>
          Order from our <a href="/menu">menu</a> for <strong>pickup</strong> (ready in about 15 to 20 minutes) or{" "}
          <strong>delivery</strong> in Saint-Roch, Saint-Sauveur, Montcalm and Old Québec (35 to 50 minutes, $4.49, free
          on orders of $50 or more before taxes, $25 minimum). You pay at pickup or at the door. Details:{" "}
          <a href="/info#delivery">Pickup &amp; delivery</a>.
        </p>
        <div className="grid">
          <div className="card">
            <p className="stat">Tue–Sun</p>
            <h3>Open Tuesday to Sunday</h3>
            <p>
              Tuesday to Thursday 11:30 to 21:30, Friday and Saturday 11:30 to 23:00, Sunday 12:00 to 21:00. Closed on
              Mondays.
            </p>
          </div>
          <div className="card">
            <p className="stat">2–12</p>
            <h3>Reservations</h3>
            <p>We take reservations for 2 to 12 people by phone or at the door. Walk-ins are always welcome at the bar.</p>
          </div>
          <div className="card">
            <p className="stat">+$4</p>
            <h3>Dietary needs</h3>
            <p>
              Vegetarian, vegan and gluten-free options are marked on the menu. Gluten-free crust is available on any
              pizza for $4.00. See <a href="/menu#allergens">allergens</a>.
            </p>
          </div>
        </div>
      </section>

      <section className="block hero" aria-labelledby="assistant">
        <div>
          <span className="eyebrow">Ask the assistant</span>
          <h2 id="assistant">Questions? Ask our assistant.</h2>
          <p className="lead">
            The chat button in the corner answers from this site, with links to the page it used. It can suggest dishes,
            add them to your order when you press the button, and tell you what is in your cart.
          </p>
        </div>
        <div className="chat-preview" aria-hidden="true">
          <div className="top">
            <strong>Fern &amp; Fire Assistant</strong>
            <span>Answers from this site, with sources</span>
          </div>
          <div className="body">
            <div className="bubble me">Is the Diavola spicy?</div>
            <div className="bubble">Yes: spicy soppressata salami and chili honey. It is $21.00 [1].</div>
            <div className="offer">
              <span>Diavola · $21.00</span>
              <span className="tag">Add to order</span>
            </div>
          </div>
        </div>
      </section>

      <section className="block" aria-labelledby="about">
        <h2 id="about">About us</h2>
        <p>
          Fern &amp; Fire opened in 2019 in a former print shop on Rue Saint-Joseph. Our oven was built in Naples and
          burns Québec maple and birch. We make our dough, sauces, desserts and lemonade in house every day.
        </p>
      </section>
    </>
  );
}
