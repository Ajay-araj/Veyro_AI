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
  return supabase?.auth.signOut();
}
