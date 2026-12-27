// Speaking to Genie and hearing the answer. Both are built into the browser.

/** The part of the browser's speech recognition that we use. TypeScript does not know it yet. */
type Recogniser = {
  lang: string;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
};
type SpeechWindow = {
  SpeechRecognition?: new () => Recogniser;
  webkitSpeechRecognition?: new () => Recogniser;
};
const { SpeechRecognition, webkitSpeechRecognition } = window as unknown as SpeechWindow;
const Speech = SpeechRecognition ?? webkitSpeechRecognition;

export const canListen = Speech !== undefined; // not in Firefox
export const canSpeak = "speechSynthesis" in window;

const PROBLEMS: Record<string, string> = {
  "not-allowed": "The microphone is blocked. Allow it in your browser's settings for this site.",
  "no-speech": "I did not hear anything. Please try again.",
  "audio-capture": "No microphone was found.",
  network: "Your browser could not reach its speech service. Please type instead.",
};

/** Listens to one sentence. The words so far go to `on.text`.
 *
 *  Indian English only: the checks that save an allergy or a limit do not read Hindi script.
 *  Returns a way to stop. After `cancel`, nothing more arrives. */
export function listen(
  on: { text: (text: string) => void; problem: (text: string) => void; end: () => void },
) {
  const recogniser = new Speech!();
  recogniser.lang = "en-IN";
  recogniser.interimResults = true;
  recogniser.onresult = ({ results }) =>
    on.text(Array.from(results, (result) => result[0].transcript).join(""));
  recogniser.onerror = ({ error }) => {
    if (error !== "aborted") on.problem(PROBLEMS[error] ?? "Listening failed. Please type instead.");
  };
  recogniser.onend = on.end;
  recogniser.start();
  const finish = () => recogniser.stop(); // keeps what was heard
  const cancel = () => {
    recogniser.onresult = () => {};
    recogniser.onerror = () => {};
    recogniser.stop();
  };
  return { finish, cancel };
}

/** Reads a reply aloud. Rupee signs become words, and order numbers are left out. */
export function speak(text: string) {
  const words = text
    .replace(/₹(\d+)/g, "$1 rupees")
    .replace(/(\d+) ×/g, "$1")
    .replace(/Order number: \S+/, "");
  hush();
  const speech = new SpeechSynthesisUtterance(words);
  speech.lang = "en-IN";
  speechSynthesis.speak(speech);
}

export const hush = () => {
  if (canSpeak) speechSynthesis.cancel();
};
