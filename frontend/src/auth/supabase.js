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

/**
 * Sign in with Google: name and email only, so every Google account can use
 * Veyro. Gmail permission is asked for separately (connectGmail), only when the
 * person applies by email; while the Google app is in testing, only its test
 * users can grant that.
 */
export function signInWithGoogle() {
  return supabase.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: window.location.origin },
  });
}

// ---- Gmail: create drafts with the resume attached (scope gmail.compose) ----
// Google's token for Gmail comes back right after the sign-in that asked for
// Gmail access and lasts about an hour; it is kept in this browser only.
// Nothing is ever sent: the person presses Send in Gmail.
export const GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.compose";
const GMAIL_KEY = "veyro.gmail";
const GMAIL_PENDING = "veyro.gmail.asking";
const TOKEN_LIFETIME_MS = 55 * 60 * 1000;

if (supabase) {
  supabase.auth.onAuthStateChange((_event, session) => {
    // Only the token from a Gmail sign-in carries the Gmail permission.
    if (session?.provider_token && localStorage.getItem(GMAIL_PENDING)) {
      localStorage.removeItem(GMAIL_PENDING);
      localStorage.setItem(
        GMAIL_KEY,
        JSON.stringify({ token: session.provider_token, expiresAt: Date.now() + TOKEN_LIFETIME_MS })
      );
    }
  });
}

/** Ask Google for permission to create Gmail drafts (returns to Veyro afterwards). */
export function connectGmail() {
  localStorage.setItem(GMAIL_PENDING, "1");
  return supabase.auth.signInWithOAuth({
    provider: "google",
    options: {
      redirectTo: window.location.origin,
      scopes: GMAIL_SCOPE,
      queryParams: { access_type: "offline" },
    },
  });
}

/** The Gmail token if it is still valid, else null. */
export function getGmailToken() {
  try {
    const saved = JSON.parse(localStorage.getItem(GMAIL_KEY) || "null");
    return saved && saved.expiresAt > Date.now() ? saved.token : null;
  } catch {
    return null;
  }
}

export function forgetGmailToken() {
  localStorage.removeItem(GMAIL_KEY);
}

export function signOut() {
  forgetGmailToken();
  localStorage.removeItem(GMAIL_PENDING);
  return supabase?.auth.signOut();
}

/** The signed-in person's email address, or null. */
export async function getUserEmail() {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.user?.email ?? null;
}
