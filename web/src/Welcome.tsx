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

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      const body = isNew ? { email, password, ...toBody(profile) } : { email, password };
      const path = isNew ? "/auth/signup" : "/auth/login";
      setToken((await call<{ token: string }>(path, "POST", body)).token);
      onLogIn();
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  };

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
