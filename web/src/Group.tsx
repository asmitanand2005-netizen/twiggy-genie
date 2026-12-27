import { type FormEvent, useState } from "react";
import { type Cart, call } from "./api";
import { ALLERGENS, DIETS } from "./ProfileFields";

const NOBODY = { person: "", diet: "nonveg", allergens: [] as string[] };

/** The other people eating. The server then refuses any dish that is unsafe for one of them. */
export default function Group({ cart, onCart }: { cart: Cart; onCart: (cart: Cart) => void }) {
  const [adding, setAdding] = useState(false);
  const [guest, setGuest] = useState(NOBODY);
  const [problem, setProblem] = useState("");

  const add = async (event: FormEvent) => {
    event.preventDefault();
    setProblem("");
    try {
      onCart(await call<Cart>("/cart/guests", "POST", guest));
      setGuest(NOBODY);
      setAdding(false);
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const needs = (person: Cart["guests"][number]) =>
    [
      person.diet !== "nonveg" && DIETS[person.diet as keyof typeof DIETS],
      ...person.allergens.map((a) => `no ${a.replaceAll("_", " ")}`),
    ]
      .filter(Boolean)
      .join(", ") || "Eats everything";

  return (
    <section className="group" aria-label="People eating">
      {cart.guests.length > 0 && (
        <>
          <h3>You and {cart.guests.length} more</h3>
          <ul>
            {cart.guests.map((person) => (
              <li key={person.person}>
                <span>{person.person}</span>
                <span className="quiet">{needs(person)}</span>
              </li>
            ))}
          </ul>
          <p className="quiet">
            Every dish must suit everyone. Guests are for this order only.
            {cart.share_per_person && ` Split equally: about ₹${cart.share_per_person} each.`}
          </p>
        </>
      )}
      {!adding ? (
        <button className="link" onClick={() => setAdding(true)}>
          {cart.guests.length > 0 ? "Add another person" : "Order for a group"}
        </button>
      ) : (
        <form onSubmit={add} className="stack">
          <label>
            Who is eating with you?
            <input
              autoFocus
              required
              maxLength={40}
              placeholder="Name"
              value={guest.person}
              onChange={(e) => setGuest({ ...guest, person: e.target.value })}
            />
          </label>
          <label>
            They eat
            <select
              value={guest.diet}
              onChange={(e) => setGuest({ ...guest, diet: e.target.value })}
            >
              {Object.entries(DIETS).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <fieldset>
            <legend>Allergic to</legend>
            <div className="chips">
              {Object.entries(ALLERGENS).map(([key, name]) => (
                <label key={key} className="chip">
                  <input
                    type="checkbox"
                    checked={guest.allergens.includes(key)}
                    onChange={(e) =>
                      setGuest({
                        ...guest,
                        allergens: e.target.checked
                          ? [...guest.allergens, key]
                          : guest.allergens.filter((a) => a !== key),
                      })
                    }
                  />
                  {name}
                </label>
              ))}
            </div>
          </fieldset>
          {problem && (
            <p role="alert" className="problem">
              {problem}
            </p>
          )}
          <div>
            <button className="primary">Add person</button>{" "}
            <button type="button" className="link" onClick={() => setAdding(false)}>
              Never mind
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
