# Skip Raid Report

When Haters raid your Waiting Room while you are out, the game shows a raid insurance report the next time you come back, and you have to press a button to get past it. With this mod the report is skipped.

Nothing else changes: the raid still happens, what was taken is still taken, your insurance still pays back what it covers, and the Waiting Room still shows the damage. Only the report screen is left out.

## How it works

The Waiting Room's script step that shows the report (`BrgSeqAct_ShowRaidInsuranceResult`) first checks whether there is anything to show: if your Waiting Room was not raided, it ends at once and the arrival carries on. The mod changes that one check, `mAssaulted == 0`, to `mAssaulted >= 0`, which is always true, so the step always takes that way out. One byte of `BrgGame.upk`.

Needs the game's file check switched off for `BrgGame.upk` (the manager asks, as for any mod that changes it).
