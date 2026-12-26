import type { Dish } from "./api";

const KIND = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };

export default function DishCard(props: {
  dish: Dish;
  busy: boolean;
  onAdd: (dish: Dish) => void;
  showRestaurant?: boolean;
}) {
  const { dish } = props;
  const spice = dish.spice_level === 0 ? "Not spicy" : `Spice ${dish.spice_level} of 5`;
  return (
    <li className="dish">
      <div>
        <h3>
          <span className={`mark ${dish.veg_type}`} role="img" aria-label={KIND[dish.veg_type]} />
          {dish.name}
        </h3>
        <p>
          {props.showRestaurant && `${dish.restaurant_name} · `}★ {dish.rating} · {spice} ·{" "}
          {dish.eta_minutes} min
        </p>
      </div>
      <strong>₹{dish.price}</strong>
      <button disabled={props.busy} onClick={() => props.onAdd(dish)} aria-label={`Add ${dish.name}`}>
        Add
      </button>
    </li>
  );
}
