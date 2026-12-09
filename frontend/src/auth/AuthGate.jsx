import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { authEnabled, signInWithGoogle, supabase } from "./supabase";

/**
 * Shows the sign-in screen until there is a Supabase session, then renders
 * children(user). With sign-in off (no Supabase settings), renders
 * children(null) straight away.
 */
export default function AuthGate({ children }) {
  const [session, setSession] = useState(undefined); // undefined = still checking
  const [error, setError] = useState("");
  const [redirecting, setRedirecting] = useState(false);

  useEffect(() => {
    if (!authEnabled) return undefined;
    supabase.auth.getSession().then(({ data }) => setSession(data.session ?? null));
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next ?? null));
    return () => data.subscription.unsubscribe();
  }, []);

  if (!authEnabled) return children(null);

  if (session === undefined) {
    return (
      <div className="flex h-screen items-center justify-center bg-paper text-ink-secondary">
        <Loader2 className="animate-spin" size={20} strokeWidth={1.5} />
      </div>
    );
  }

  if (session) return children(session.user);

  async function handleGoogle() {
    setError("");
    setRedirecting(true);
    const { error: signInError } = await signInWithGoogle();
    if (signInError) {
      setError(signInError.message || "Couldn't start Google sign-in.");
      setRedirecting(false);
    }
  }

  return (
    <main className="grid min-h-screen bg-paper text-ink md:grid-cols-[55%_45%]">
      <section className="flex flex-col justify-center px-8 py-12 md:px-12">
        <div className="flex w-full max-w-lg flex-col gap-8">
          <header className="flex flex-col gap-2">
            <h1 className="font-display text-display text-ink">Veyro</h1>
            <p className="text-lg font-medium leading-relaxed text-ink-secondary">
              Find jobs worth applying to, and apply in one click.
            </p>
          </header>
          <ul className="flex flex-col border-t border-hairline">
            <li className="border-b border-hairline py-4">Searches LinkedIn, Naukri, Indeed and company sites.</li>
            <li className="border-b border-hairline py-4">Scores every job out of 5 against your resume.</li>
            <li className="border-b border-hairline py-4">
              Writes your CV and cover letter, and sends from your own Gmail.
            </li>
          </ul>
          <p className="text-small text-ink-secondary">
            English · <span lang="hi">हिन्दी</span> · <span lang="ta">தமிழ்</span> ·{" "}
            <span lang="ml">മലയാളം</span> · <span lang="kn">ಕನ್ನಡ</span>
          </p>
        </div>
      </section>
      <section className="flex flex-col justify-center border-t border-hairline bg-surface px-8 py-12 md:border-l md:border-t-0 md:px-12">
        <div className="flex w-full max-w-sm flex-col gap-4">
          <button
            type="button"
            onClick={handleGoogle}
            disabled={redirecting}
            className="inline-flex w-full items-center justify-center gap-2 rounded-control border border-hairline bg-surface px-4 py-2.5 text-small font-medium transition-colors duration-150 hover:bg-surface-subtle disabled:opacity-60"
          >
            {redirecting ? <Loader2 className="animate-spin" size={16} strokeWidth={1.5} /> : <GoogleMark />}
            Continue with Google
          </button>
          {error && <p className="text-small text-rejected">{error}</p>}
          <p className="text-small text-ink-secondary">
            We only read your profile email. Gmail access is asked for separately, only when you apply by email.
          </p>
        </div>
      </section>
    </main>
  );
}

function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.9 6.1C12.5 13.6 17.8 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.1 5.3-4.6 7l7.1 5.5c4.2-3.9 7.2-9.6 7.2-17z" />
      <path fill="#FBBC05" d="M10.6 28.6c-.5-1.4-.8-3-.8-4.6s.3-3.2.8-4.6l-7.9-6.1C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.9-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.1-5.5c-2 1.4-4.6 2.2-8.8 2.2-6.2 0-11.5-4.1-13.4-9.9l-7.9 6.1C6.6 42.6 14.6 48 24 48z" />
    </svg>
  );
}
