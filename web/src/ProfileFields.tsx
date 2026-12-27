import type { Profile } from "./api";

// Allergens typed by hand are kept apart from the ticked ones until they are sent.
export type ProfileInput = Omit<Profile, "email"> & { other: string };

export const toForm = ({ email: _, ...profile }: Profile): ProfileInput => ({
  ...profile,
  allergens: profile.allergens.filter((a) => a in ALLERGENS),
  other: profile.allergens
    .filter((a) => !(a in ALLERGENS))
    .join(", ")
    .replaceAll("_", " "),
});

export const toBody = ({ other, ...profile }: ProfileInput) => ({
  ...profile,
  allergens: other.trim() ? [...profile.allergens, other] : profile.allergens,
});

export const EMPTY_PROFILE: ProfileInput = {
  diet: "nonveg",
  allergens: [],
  other: "",
  budget: null,
  city: "Bengaluru",
  address: "",
};

export const DIETS = { veg: "Vegetarian", eggetarian: "Eggetarian", jain: "Jain", nonveg: "Everything" };
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
export const ALLERGENS = {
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
            value={value.other}
            onChange={(e) => set({ other: e.target.value })}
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
