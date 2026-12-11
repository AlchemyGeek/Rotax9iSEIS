---
hide:
  - toc
---

# Privacy Policy

**Effective date: December 10, 2026**

SlingologyEIS is a free, open-source analytics tool for Rotax iS aircraft engines. This page
explains what it does — and does not do — with your data.

## By default, nothing leaves your computer

SlingologyEIS needs no account and no sign-in to use. Your engine logs stay in the folders you
keep them in; the app reads them and keeps its analysis (workspaces, baselines, your journal
entries) in your browser or on your own disk. Nothing is uploaded to us or to anyone else, and
we have no server that sees your flight data. There is nothing for us to lose, sell, or be asked
to hand over, because we never have it.

## Google Drive sync (optional)

SlingologyEIS offers an optional feature that lets you sync a workspace's artifacts and the
logs it references across your own devices, using your own Google Drive. This is off by default
for every workspace — nothing syncs unless you explicitly turn it on.

If you do turn it on:

- **What we ask for.** We request the `drive.file` permission scope, which is the narrowest
  scope Google offers for Drive access. It lets SlingologyEIS see and manage *only the files it
  creates itself, or that you explicitly open with Google's file picker* — never your other
  Drive files, never your email, calendar, contacts, or anything else in your Google Account.
- **What we store there.** Only your own workspace manifests and artifacts (baselines, models,
  insight rules, your journal, your studies), plus copies of the flight logs those workspaces
  reference, deduplicated in a folder in your own Drive; the details and notes of the aircraft
  those workspaces belong to; and, only if you also turn on document sync for an aircraft, copies
  of the manuals and records in that aircraft's documents folders. This is a mirror of data that already
  exists on your computer — it exists in Drive only so your other devices can read it.
- **Who can see it.** Only you. SlingologyEIS does not have a server account of its own with
  access to your Drive; every read and write happens directly between the app running on your
  device and your Google Account, using a token that lives only on your own devices.
- **How to turn it off.** Turn the per-workspace sync toggle off in Settings, or revoke
  SlingologyEIS's access at any time from your [Google Account permissions
  page](https://myaccount.google.com/permissions). Revoking access does not delete what is
  already in your Drive; you can delete that yourself from Drive like any other file.

## What we don't do

- We don't run ads or trackers, and we don't use analytics that identify you.
- We don't sell or share your data with third parties, Google data included.
- We don't use your data to train any model.

Our use and transfer of information received from Google APIs adheres to the [Google API
Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements, in every respect.

## Open source

SlingologyEIS's code is public. If you'd rather verify any of the above yourself than take our
word for it, the source is on
[GitHub](https://github.com/AlchemyGeek/Rotax9iSEIS).

## Changes to this policy

If this policy changes in a way that affects what we access or how we use it, we'll update this
page and change the effective date above.

## Contact

Questions, or something above doesn't match what you're seeing? [Open an issue on
GitHub](https://github.com/AlchemyGeek/Rotax9iSEIS/issues) or use the [feedback
form](https://feedback.slingology.synology.me/).
