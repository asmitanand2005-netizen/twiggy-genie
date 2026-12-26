import type { Profile } from "./api";

export type ProfileInput = Omit<Profile, "email">;

export const EMPTY_PROFILE: ProfileInput = {
  diet: "nonveg",
  allergens: [],
  budget: null,
  city: "Bengaluru",
  address: "",
};

const DIETS = { veg: "Vegetarian", eggetarian: "Eggetarian", jain: "Jain", nonveg: "Everything" };
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const ALLERGENS = {
  peanut: "Peanut",
  tree_nut: "Tree nuts",
  dairy: "Dairy",
  gluten: "Gluten",
  soy: "Soy",
  egg: "Egg",
  shellfish: "Shellfish",
};

/** The same fields at sign-up and on the account page. */
export default function ProfileFields(props: {
  value: ProfileInput;
  onChange: (value: ProfileInput) => void;
}) {
  const { value, onChange } = props;
  const set = (change: Partial<ProfileInput>) => onChange({ ...value, ...change });
  const others = value.allergens.filter((a) => !(a in ALLERGENS));
  const known = value.allergens.filter((a) => a in ALLERGENS);

  return (
    <>
      <fieldset>
        <legend>I eat</legend>
        <div className="chips">
          {Object.entries(DIETS).map(([key, name]) => (
            <label key={key} className="chip">
              <input
                type="radio"
                name="diet"
                checked={value.diet === key}
                onChange={() => set({ diet: key })}
              />
              {name}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>I'm allergic to</legend>
        <div className="chips">
          {Object.entries(ALLERGENS).map(([key, name]) => (
            <label key={key} className="chip">
              <input
                type="checkbox"
                checked={value.allergens.includes(key)}
                onChange={(e) =>
                  set({
                    allergens: e.target.checked
                      ? [...value.allergens, key]
                      : value.allergens.filter((a) => a !== key),
                  })
                }
              />
              {name}
            </label>
          ))}
        </div>
        <label>
          Anything else
          <input
            placeholder="For example sesame, fish"
            defaultValue={others.join(", ").replaceAll("_", " ")}
            onChange={(e) =>
              set({ allergens: [...known, ...(e.target.value.trim() ? [e.target.value] : [])] })
            }
          />
        </label>
      </fieldset>
      <div className="row">
        <label>
          City
          <select value={value.city} onChange={(e) => set({ city: e.target.value })}>
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label>
          Usual budget, ₹ (optional)
          <input
            type="number"
            min={1}
            inputMode="numeric"
            value={value.budget ?? ""}
            onChange={(e) => set({ budget: e.target.value ? Number(e.target.value) : null })}
          />
        </label>
      </div>
      <label>
        Delivery address
        <input
          placeholder="Flat, street, area"
          maxLength={300}
          autoComplete="street-address"
          value={value.address}
          onChange={(e) => set({ address: e.target.value })}
        />
      </label>
    </>
  );
}
