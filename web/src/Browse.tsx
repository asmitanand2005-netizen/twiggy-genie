import { type FormEvent, useCallback, useEffect, useState } from "react";
import { type Cart, call, type Dish, type Menu, type Restaurant } from "./api";
import DishCard from "./DishCard";

const CUISINES = [
  "South Indian",
  "North Indian",
  "Chinese",
  "Street Food",
  "Healthy",
  "Seafood",
  "Biryani",
  "Desserts",
];

export default function Browse(props: { city: string; onCart: (cart: Cart) => void }) {
  const [query, setQuery] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [found, setFound] = useState<Restaurant[] | null>(null);
  const [closed, setClosed] = useState<string[]>([]);
  const [menu, setMenu] = useState<Menu | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const attempt = useCallback(async (work: () => Promise<void>) => {
    setBusy(true);
    setProblem("");
    try {
      await work();
    } catch (error) {
      setProblem((error as Error).message);
    }
    setBusy(false);
  }, []);

  const search = useCallback(
    (words: string, kind: string) =>
      attempt(async () => {
        const filters = new URLSearchParams({ limit: "40" });
        if (words) filters.set("query", words);
        if (kind) filters.set("cuisine", kind);
        const reply = await call<{ restaurants: Restaurant[]; closed_restaurants: string[] }>(
          `/restaurants?${filters}`,
        );
        setClosed(reply.closed_restaurants);
        setFound(reply.restaurants);
        setMenu(null);
      }),
    [attempt],
  );

  useEffect(() => {
    search("", "");
  }, [search]);

  const add = (dish: Dish) =>
    attempt(async () => props.onCart(await call<Cart>("/cart", "POST", { dish_id: dish.dish_id })));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    search(query, cuisine);
  };

  const errorLine = problem && (
    <p role="alert" className="problem">
      {problem}
    </p>
  );

  if (menu)
    return (
      <div className="page">
        <button className="link" onClick={() => setMenu(null)}>
          ← All restaurants
        </button>
        <h1>{menu.restaurant.name}</h1>
        <p className="quiet">
          {menu.restaurant.cuisine} · ★ {menu.restaurant.rating}
          {menu.hidden_dish_count > 0 &&
            ` · ${menu.hidden_dish_count} dishes hidden because they don't fit your profile`}
        </p>
        {menu.warnings.map((warning) => (
          <p key={warning} className="warning">
            {warning}
          </p>
        ))}
        {errorLine}
        <ul className="dishes">
          {menu.dishes.map((dish) => (
            <DishCard key={dish.dish_id} dish={dish} busy={busy} onAdd={add} />
          ))}
        </ul>
      </div>
    );

  return (
    <div className="page">
      <h1>Open in {props.city}</h1>
      <form className="search" onSubmit={submit}>
        <input
          aria-label="Search"
          placeholder="Dish or restaurant"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="Cuisine"
          value={cuisine}
          onChange={(e) => {
            setCuisine(e.target.value);
            search(query, e.target.value);
          }}
        >
          <option value="">Every cuisine</option>
          {CUISINES.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <button className="primary" disabled={busy}>
          Search
        </button>
      </form>
      {errorLine}
      {found?.length === 0 && (
        <p className="quiet">
          {closed.length > 0
            ? `Closed right now: ${closed.join(", ")}.`
            : "Nothing matches that and fits your profile. Try fewer words."}
        </p>
      )}
      <ul className="restaurants">
        {found?.map((r) => (
          <li key={r.restaurant_id}>
            <button
              onClick={() =>
                attempt(async () =>
                  setMenu(await call<Menu>(`/restaurants/${r.restaurant_id}/menu`)),
                )
              }
            >
              <strong>{r.name}</strong>
              <span>
                {r.cuisine} · ★ {r.rating}
              </span>
              <span className="quiet">
                {r.top_dishes
                  .slice(0, 2)
                  .map((d) => d.name)
                  .join(", ")}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
