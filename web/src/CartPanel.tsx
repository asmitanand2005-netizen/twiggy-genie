import { useState } from "react";
import { type Cart, call } from "./api";
import Group from "./Group";

export default function CartPanel(props: {
  cart: Cart | null;
  open: boolean; // only matters on small screens, where the cart covers the page
  onClose: () => void;
  onCart: (cart: Cart) => void;
  onReview: () => void;
}) {
  const { cart } = props;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const change = async (method: string, body?: unknown) => {
    setBusy(true);
    setProblem("");
    try {
      props.onCart(await call<Cart>("/cart", method, body));
    } catch (error) {
      setProblem((error as Error).message);
    }
    setBusy(false);
  };
  const setQuantity = (dish_id: string, quantity: number) =>
    change("POST", { dish_id, quantity, mode: "set" });
  const hasLimits = !!cart?.max_total || !!cart?.exclude_allergens.length || !!cart?.guests.length;

  return (
    <aside className={props.open ? "cart open" : "cart"} aria-label="Cart">
      <div className="cart-head">
        <h2>{cart?.restaurant_name ?? "Your cart"}</h2>
        <button className="link close" onClick={props.onClose}>
          Close
        </button>
      </div>
      {!cart?.items.length ? (
        <p className="quiet">Nothing here yet. Ask Genie, or pick from a menu.</p>
      ) : (
        <>
          <ul>
            {cart.items.map((item) => (
              <li key={item.dish_id}>
                <span>{item.name}</span>
                <span>₹{item.line_total}</span>
                <div className="stepper">
                  <button
                    disabled={busy}
                    aria-label={`One less ${item.name}`}
                    onClick={() => setQuantity(item.dish_id, item.quantity - 1)}
                  >
                    −
                  </button>
                  <span aria-label="Quantity">{item.quantity}</span>
                  <button
                    disabled={busy || item.quantity >= 20}
                    aria-label={`One more ${item.name}`}
                    onClick={() => setQuantity(item.dish_id, item.quantity + 1)}
                  >
                    +
                  </button>
                </div>
              </li>
            ))}
          </ul>
          <dl>
            <dt>Delivery</dt>
            <dd>₹{cart.delivery_fee}</dd>
            <dt className="total">Total</dt>
            <dd className="total">₹{cart.total}</dd>
          </dl>
          <p className="quiet">Arrives in about {cart.eta_minutes} minutes</p>
        </>
      )}
      {cart && <Group cart={cart} onCart={props.onCart} />}
      {cart?.max_total && <p className="quiet">Limit for this order: ₹{cart.max_total}</p>}
      {!!cart?.exclude_allergens.length && (
        <p className="quiet">
          Also avoiding: {cart.exclude_allergens.join(", ").replaceAll("_", " ")}
        </p>
      )}
      {cart?.warnings.map((warning) => (
        <p key={warning} className="warning">
          {warning}
        </p>
      ))}
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
      {!!cart?.items.length && (
        <button className="primary" disabled={busy} onClick={props.onReview}>
          Review order
        </button>
      )}
      {(!!cart?.items.length || hasLimits) && (
        <button className="link" disabled={busy} onClick={() => change("DELETE")}>
          {hasLimits ? "Clear cart and limits" : "Clear cart"}
        </button>
      )}
    </aside>
  );
}
