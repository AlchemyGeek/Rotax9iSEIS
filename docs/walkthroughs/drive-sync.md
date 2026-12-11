# Use a workspace on more than one computer

*Ten minutes. Keep a workspace up to date on every computer and browser you use — the laptop at the hangar, the desktop at home, Claude Desktop — through your own Google Drive. You need a Google account. Nothing syncs until you turn it on for a workspace.*

**In brief.** Turning on **Google Drive sync** for a workspace puts a copy of it in a `SlingologyEIS` folder in your own Google Drive. Every computer you use keeps its own working copy and Drive carries the changes between them: a filter you set at home is there at the hangar, and a flight analysed on the laptop shows up on the desktop. You can keep working offline, and your changes are sent when you're back online. Drive sync is only for your own computers; to give a workspace to someone else, [export it](export-import.md).

## What travels

- **Your flights and their analyses**, so another computer shows the whole workspace straight away without re-analysing anything.
- **Your decisions**: filters, rule edits, excluded flights, pinned references, notes on flights, the Journal and the workspace's settings.
- **Investigation notebooks.**
- **The logs your flights come from.** Each log is stored in Drive only once, however many workspaces use it. Another computer downloads a log only when you open its flight, and then keeps it, so it opens even without a network after that.
- **The aircraft's details and notes**, along with any of its workspaces you sync.
- **The aircraft's manuals and records**, only if you turn that on separately ([step 6](#6-the-aircrafts-manuals-and-records)).

Some things stay on each computer: where your log folders are on that computer, and anything you haven't turned sync on for. A workspace you import, or receive with *Move my workspace*, isn't synced until you turn sync on for it.

## 1. Sign in with Google

Open **Settings → App**. The **Google Drive** panel is below *Storage* (or *Data location*). Click **Sign in with Google**.

- **In the browser**, a Google window opens; if nothing appears, allow pop-ups for the site. The sign-in lasts about an hour. When it runs out, the panel says so and offers **Sign in again**. Nothing is lost while you're signed out: your changes wait in the browser until you sign in again.
- **When the app runs on your own computer** (as a program or in the Claude Desktop extension), Google's sign-in page opens in your browser. If it doesn't open, use **Open Google's sign-in page**. You sign in once per computer: the EIS pages and the Claude Desktop extension share that sign-in.

EIS asks Google for access only to the files it creates in your Drive. It can't see your other files, your email or anything else in your Google account. The [privacy policy](../legal/privacy-policy.md) has the details.

## 2. Turn sync on for a workspace

Under **This workspace**, tick **Sync this workspace with Google Drive**. The first sync sends the workspace and its logs to Drive. The panel shows what it is doing while it works and, when it's done, what it did: *Synced at 14:05: sent 14 changes and 63 logs.*

The panel then shows when the workspace last synced, any changes not yet in Drive, and the last problem, if there was one. Sync is set per workspace, so turn it on for each workspace you want on other computers.

## 3. Open it on your other computer

On the other computer, open the app, go to **Settings → App → Google Drive**, sign in with the same Google account and click **Find workspaces in Google Drive**. Each synced workspace is listed with what happened to it here:

- *Added to this computer*: it now appears in the workspace switcher with all its flights, analyses and decisions. The logs are downloaded one at a time, when you open a flight.
- *Already synced here*: nothing to do.
- *Already on this computer (sync off)*: the workspace is here but isn't syncing; open it and turn sync on to bring it up to date.

## 4. Day to day

There is nothing to remember. When you open a synced workspace or switch to it, it picks up what changed on your other computers. A few seconds after you change something, the change is sent to Drive. In the Claude Desktop extension, Claude picks up changes when it opens the workspace and every five minutes after that, and what Claude writes, such as a notebook, is sent the same way.

**Sync now** is there for when you're about to leave one computer for another and want everything sent right away.

## 5. When the same thing changed on two computers

If you changed the same thing, such as a filter or the aircraft's notes, on two computers before either had synced, EIS doesn't let one change overwrite the other. Under **Conflicts**, the panel names what clashed, and both copies are kept: yours on this computer, the other computer's in Drive. **Reload from Google Drive** takes Drive's copy; then make your change again. EIS never merges two edits. A flight's analysis never conflicts, because it can always be worked out again from the log.

## 6. The aircraft's manuals and records

This applies only when the app runs on your own computer (as a program or in the Claude Desktop extension), because only there does EIS read your [documents folders](aircraft-documents.md).

Under **This aircraft**, tick **Also sync this aircraft's documents**. Before it starts, the panel tells you how many files this computer would upload and how big they are; there is no size limit, and the space they take in Drive is your own. One of the aircraft's workspaces must already be synced.

On another computer, the documents are listed under the same folder names, and each one is downloaded the first time Claude reads it. EIS still never changes anything in your own documents folders. The switch is shared by every computer that syncs the aircraft: turning it on or off on one turns it on or off on all of them.

## 7. Turning it off, and deleting from Drive

- **Turning sync off** stops this computer syncing that workspace. Its copy in Drive stays; turning sync on again picks up where it left off.
- **Delete from Google Drive…** first shows what it would remove: the workspace's copy and the logs that no other synced workspace uses. Confirm, and they go to Drive's trash, which keeps them for 30 days. Your other computers stop syncing the workspace and keep their own copies, and nothing on this computer is deleted. On a computer whose flights came from Google Drive, delete from a computer that has the logs in its own folders instead.
- **Delete documents from Google Drive…** does the same for the aircraft's documents and turns their sync off on every computer.
- **Sign out** removes the sign-in from this computer or browser. Your workspaces stay set to sync and carry on once you sign in again.

If you remove EIS's access in your Google account, or the sign-in stops being accepted, EIS turns sync off for every workspace on that computer and deletes nothing. Sign in again, then turn sync back on for each workspace; it picks up from the same folder in Drive.

## Sync or export?

| | Google Drive sync | [Export](export-import.md) |
|---|---|---|
| For | You, on your own computers | Another pilot, your mechanic, or a backup |
| Keeps up to date | Yes, automatically | No, it's a snapshot |
| Needs a Google account | Yes | No |
| Logs | Sent once to your Drive; downloaded when a flight is opened | In the zip, if you include them, and can be anonymised |

Don't share your `SlingologyEIS` folder in Drive with someone else to give them a workspace. Send them an export.

**Next:** [Export and import](export-import.md). For where each copy lives, see [Logs, flights and workspaces](../concepts/logs-flights-workspaces.md).
