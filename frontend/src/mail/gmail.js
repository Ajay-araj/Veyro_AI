// One-click apply by email: build the email (letter + resume PDF) and open it
// as a Gmail draft, ready to send. Runs in the browser with the person's own
// Gmail permission; nothing goes through Veyro's server and nothing is sent
// until they press Send in Gmail.
import { forgetGmailToken, getGmailToken, getUserEmail } from "../auth/supabase";

const EMAIL_RE = /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i;

/** The first email address in a job's text, if it lists one. */
export function findEmail(text) {
  const match = (text || "").match(EMAIL_RE);
  return match ? match[0] : "";
}

function bytesToBase64(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

const utf8Base64 = (text) => bytesToBase64(new TextEncoder().encode(text));
const wrap76 = (b64) => b64.replace(/.{1,76}/g, "$&\r\n");
const toBase64Url = (b64) => b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

async function buildMime({ to, subject, body, attachment }) {
  const boundary = `veyro_${Math.random().toString(36).slice(2)}`;
  const lines = [
    `To: ${to}`,
    `Subject: =?UTF-8?B?${utf8Base64(subject)}?=`,
    "MIME-Version: 1.0",
    `Content-Type: multipart/mixed; boundary="${boundary}"`,
    "",
    `--${boundary}`,
    'Content-Type: text/plain; charset="UTF-8"',
    "Content-Transfer-Encoding: base64",
    "",
    wrap76(utf8Base64(body)),
  ];
  if (attachment) {
    const name = attachment.filename.replace(/[^\w.\- ]/g, "_");
    const pdf = new Uint8Array(await attachment.blob.arrayBuffer());
    lines.push(
      `--${boundary}`,
      `Content-Type: application/pdf; name="${name}"`,
      `Content-Disposition: attachment; filename="${name}"`,
      "Content-Transfer-Encoding: base64",
      "",
      wrap76(bytesToBase64(pdf))
    );
  }
  lines.push(`--${boundary}--`);
  return toBase64Url(utf8Base64(lines.join("\r\n")));
}

export class GmailNotConnected extends Error {}
/** Signed in with permission, but the Gmail API is off in the Google Cloud project. */
export class GmailApiDisabled extends Error {}

/** Create a Gmail draft and return the URL that opens it. */
export async function createGmailDraft({ to, subject, body, attachment }) {
  const token = getGmailToken();
  if (!token) throw new GmailNotConnected("Connect Gmail first.");
  const raw = await buildMime({ to, subject, body, attachment });
  const resp = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/drafts", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ message: { raw } }),
  });
  if (resp.status === 401 || resp.status === 403) {
    // Google says why: the API is switched off, the permission is missing, or it expired.
    let reason = "";
    let message = "";
    try {
      const data = await resp.json();
      reason = data?.error?.errors?.[0]?.reason || data?.error?.status || "";
      message = data?.error?.message || "";
    } catch {
      // no details
    }
    if (reason === "accessNotConfigured" || /has not been used|is disabled/i.test(message)) {
      throw new GmailApiDisabled(
        "The Gmail API is switched off in your Google Cloud project. Turn it on (APIs & Services → Library → Gmail API → Enable), wait a minute, and try again."
      );
    }
    forgetGmailToken();
    throw new GmailNotConnected(
      resp.status === 401
        ? "Gmail permission expired (it lasts about an hour). Allow Gmail access again to renew it."
        : "Gmail permission to create drafts wasn't granted. Press Allow Gmail access and tick the Gmail box."
    );
  }
  if (!resp.ok) throw new Error(`Gmail could not create the draft (HTTP ${resp.status}).`);
  const draft = await resp.json();
  const me = await getUserEmail();
  const account = me ? `?authuser=${encodeURIComponent(me)}` : "";
  return `https://mail.google.com/mail/${account}#drafts?compose=${draft.message.id}`;
}

/** Plain Gmail compose window with the text filled in (no attachment possible). */
export function gmailComposeUrl({ to, subject, body }) {
  const q = new URLSearchParams({ view: "cm", fs: "1", to, su: subject, body });
  return `https://mail.google.com/mail/?${q.toString()}`;
}
