import { MENU, TAG_INFO, type Product } from "../data/menu";
import { money } from "../store/rules";
import { useDispatch } from "../store/useOrderStore";

/** One menu item. Keep this markup: the chatbot's crawler reads the product from the button's
 * data-id/data-name/data-price, and the <article> + <h3> gives each item its own search section. */
function MenuItem({ item }: { item: Product }) {
  const dispatch = useDispatch();
  const words = item.tags.map((t) => TAG_INFO[t].word).join(", ");
  return (
    <article className="item">
      <div className="item-head">
        <h3 className="item-name">{item.name}</h3>
        <p className="item-price">
          {item.tags.map((t) => (
            <span key={t} className={TAG_INFO[t].className} title={TAG_INFO[t].title}>
              {t}
            </span>
          ))}
          {item.tags.length > 0 && " "}
          {money(item.price)}
        </p>
      </div>
      <p className="item-desc">
        {item.desc}
        {words && ` (${words})`}
      </p>
      <button
        className="btn small"
        type="button"
        data-add=""
        data-id={item.id}
        data-name={item.name}
        data-price={item.price.toFixed(2)}
        onClick={() =>
          dispatch({ type: "cart/add", line: { id: item.id, name: item.name, price: item.price } })
        }
      >
        Add to order
      </button>
    </article>
  );
}

export function MenuPage() {
  return (
    <>
      <h1>Menu</h1>
      <p className="lead">
        Wood-fired pizza, small plates and desserts. Prices in Canadian dollars, before taxes (GST 5% and QST
        9.975%). Order for pickup or delivery with the <strong>Add to order</strong> buttons, or come in and sit
        down.
      </p>
      <p>
        Legend: <span className="tag">V</span> vegetarian · <span className="tag">VG</span> vegan ·{" "}
        <span className="tag gf">GF</span> gluten-free · <span className="tag hot">S</span> spicy. Every pizza is 12
        inches (about 30 cm), 8 slices. Gluten-free crust on any pizza: +$4.00. Ask about allergens before you
        order: see <a href="/allergens">Allergens &amp; dietary needs</a>.
      </p>
      <ul className="menu-nav">
        {MENU.map((s) => (
          <li key={s.anchor}>
            <a href={`#${s.anchor}`}>{s.short}</a>
          </li>
        ))}
      </ul>
      {MENU.map((s) => (
        <section key={s.anchor} aria-labelledby={s.anchor}>
          <h2 id={s.anchor}>{s.title}</h2>
          {s.intro && <p>{s.intro}</p>}
          <div className="menu-list">
            {s.items.map((item) => (
              <MenuItem key={item.id} item={item} />
            ))}
          </div>
        </section>
      ))}
    </>
  );
}
