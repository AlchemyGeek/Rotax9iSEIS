// Spec 17 Session D — the browser's own Google sign-in (§7): Google
// Identity Services' token client with the project's Web application
// client, scope drive.file. A popup, no redirect, no client secret; the
// access token lives about an hour and is handed to the engine worker,
// which speaks Drive itself (slingology_eis/drive/browser.py).
//
// The Web client id is not a secret — it is in every page that signs in —
// and is committed here by the owner's decision (Spec 17 v0.10). Every
// client of the Cloud project shares the app's Drive folder (§16.8).

export const GOOGLE_WEB_CLIENT_ID = "887739570633-qbf58bgs3oi47rkou84p5qaomod73i93.apps.googleusercontent.com";
const SCOPE = "https://www.googleapis.com/auth/drive.file";
const GIS_SRC = "https://accounts.google.com/gsi/client";

export interface GoogleToken {
  access_token: string;
  expires_in: number;
}

/* eslint-disable @typescript-eslint/no-explicit-any */
type Gis = any;

let loading: Promise<Gis> | null = null;

function loadGis(): Promise<Gis> {
  const w = window as any;
  if (w.google?.accounts?.oauth2) return Promise.resolve(w.google);
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = GIS_SRC;
      s.async = true;
      s.onload = () => (w.google?.accounts?.oauth2 ? resolve(w.google) : reject(new Error("Google sign-in didn't load.")));
      s.onerror = () => { loading = null; reject(new Error("Google sign-in couldn't be reached. Check the connection.")); };
      document.head.appendChild(s);
    });
  }
  return loading;
}

/** Ask Google for an access token. Must run from a click (it opens a popup).
 * `prompt: ""` skips the account chooser when Google already knows the pilot. */
export async function requestGoogleToken(opts: { prompt?: "" | "consent" | "select_account" } = {}): Promise<GoogleToken> {
  const google = await loadGis();
  return new Promise((resolve, reject) => {
    const client = google.accounts.oauth2.initTokenClient({
      client_id: GOOGLE_WEB_CLIENT_ID,
      scope: SCOPE,
      callback: (resp: any) => {
        if (resp.error) reject(new Error(resp.error_description || resp.error));
        else if (!google.accounts.oauth2.hasGrantedAllScopes(resp, SCOPE)) reject(new Error("Google Drive access wasn't granted."));
        else resolve({ access_token: resp.access_token, expires_in: Number(resp.expires_in) || 3600 });
      },
      error_callback: (e: any) => reject(new Error(
        e?.type === "popup_closed" ? "The Google window was closed before signing in."
          : e?.type === "popup_failed_to_open" ? "The Google window was blocked — allow pop-ups for this site and try again."
            : e?.message || "Google sign-in didn't finish.")),
    });
    client.requestAccessToken({ prompt: opts.prompt ?? "" });
  });
}

/** Sign out: Google forgets this site's grant for the token. */
export async function revokeGoogleToken(token: string | null): Promise<void> {
  if (!token) return;
  try {
    const google = await loadGis();
    await new Promise<void>((resolve) => google.accounts.oauth2.revoke(token, () => resolve()));
  } catch {
    // Offline: the token expires within the hour regardless.
  }
}
/* eslint-enable @typescript-eslint/no-explicit-any */
