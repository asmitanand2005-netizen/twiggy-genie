import { type FormEvent, useState } from "react";
import { call, setToken } from "./api";
import ProfileFields, { EMPTY_PROFILE, toBody } from "./ProfileFields";

export default function Welcome({ onLogIn }: { onLogIn: () => void }) {
  const [isNew, setIsNew] = useState(true);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState(EMPTY_PROFILE);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  const enter = async (path: string, body: object) => {
    setBusy(true);
    setProblem("");
    try {
      setToken((await call<{ token: string }>(path, "POST", body)).token);
      onLogIn();
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (isNew) enter("/auth/signup", { email, password, ...toBody(profile) });
    else enter("/auth/login", { email, password });
  };

  // A fresh guest each time, from the same endpoint the automated tests use.
  const lookAround = () =>
    enter("/eval/token", { diet: "veg", allergens: ["peanut"], city: "Bengaluru" });

  return (
    <div className="welcome">
      <section className="pitch">
        <p className="logo">Twiggy</p>
        <h1>Say what you feel like eating.</h1>
        <p>
          Genie finds it across 120 restaurants, leaves out anything you're allergic to, and shows
          you the full bill. Nothing is ordered until you say yes.
        </p>
        <ul className="sample" aria-label="Things people ask">
          <li>something spicy under ₹300, in half an hour</li>
          <li>chicken biryani for two</li>
          <li>make it two, and less spicy</li>
        </ul>
        <div className="guest">
          <button type="button" onClick={lookAround} disabled={busy}>
            Try it without an account
          </button>
          <p>
            You'll be a vegetarian in Bengaluru with a peanut allergy. Change that any time on the
            Account page. Logging out ends the visit for good.
          </p>
        </div>
      </section>
      <form onSubmit={submit}>
        <h2>{isNew ? "Create your account" : "Welcome back"}</h2>
        <label>
          Email
          <input
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password{isNew && " (8 characters or more)"}
          <input
            type="password"
            required
            minLength={isNew ? 8 : undefined}
            autoComplete={isNew ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {isNew && <ProfileFields value={profile} onChange={setProfile} />}
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "One moment…" : isNew ? "Create account" : "Log in"}
        </button>
        <button type="button" className="link" onClick={() => setIsNew(!isNew)}>
          {isNew ? "I already have an account" : "I'm new here"}
        </button>
      </form>
    </div>
  );
}
