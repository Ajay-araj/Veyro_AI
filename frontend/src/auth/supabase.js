import { createClient } from "@supabase/supabase-js";

// Sign-in is on when both are set in frontend/.env. The publishable key is
// meant for browsers; never put a secret or service-role key in a VITE_ variable.
const url = import.meta.env.VITE_SUPABASE_URL;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;

export const supabase = url && key ? createClient(url, key) : null;
export const authEnabled = Boolean(supabase);

/** The current access token, refreshed by supabase-js when it is near expiry. */
export async function getAccessToken() {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

export function signInWithGoogle() {
  return supabase.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: window.location.origin },
  });
}

export function signOut() {
  sessionStorage.removeItem(GMAIL_KEY);
  return supabase?.auth.signOut();
}

/** The signed-in person's email address, or null. */
export async function getUserEmail() {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.user?.email ?? null;
}

// ---- Gmail: create drafts with the resume attached (scope gmail.compose) ----
// Google's token for Gmail comes back once, right after the Google sign-in
// that asked for Gmail access. It lasts about an hour and is kept only in this
// tab (sessionStorage); after that, "Connect Gmail" asks again.
const GMAIL_KEY = "veyro.gmail";
const GMAIL_PENDING = "veyro.gmail.connecting";
export const GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.compose";

if (supabase) {
  supabase.auth.onAuthStateChange((_event, session) => {
    if (session?.provider_token && sessionStorage.getItem(GMAIL_PENDING)) {
      sessionStorage.removeItem(GMAIL_PENDING);
      sessionStorage.setItem(
        GMAIL_KEY,
        JSON.stringify({ token: session.provider_token, expiresAt: Date.now() + 55 * 60 * 1000 })
      );
    }
  });
}

/** Sign in with Google again, this time asking for permission to create Gmail drafts. */
export function connectGmail() {
  sessionStorage.setItem(GMAIL_PENDING, "1");
  return supabase.auth.signInWithOAuth({
    provider: "google",
    options: {
      redirectTo: window.location.origin,
      scopes: GMAIL_SCOPE,
      queryParams: { prompt: "consent", access_type: "offline" },
    },
  });
}

/** The Gmail token if connected and not expired, else null. */
export function getGmailToken() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(GMAIL_KEY) || "null");
    return saved && saved.expiresAt > Date.now() ? saved.token : null;
  } catch {
    return null;
  }
}

export function forgetGmailToken() {
  sessionStorage.removeItem(GMAIL_KEY);
}
