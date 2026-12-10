---
title: VPN, Citrix and remote access
category: network
---
## Working from home or on call
1. Install the GlobalProtect VPN from https://itportal.example.org > Software (company laptops already have it).
2. Connect to portal vpn.example.org and approve the MFA prompt.
3. Open the Citrix workspace at https://apps.example.org to launch Epic and other clinical apps.

## VPN connects but apps don't load
- Disconnect and reconnect the VPN.
- Make sure you are not on a guest or hotel network that blocks VPN; try your phone's hotspot.
- Restart the laptop if it has been asleep for several days (certificates refresh at startup).

## Citrix says "cannot start app"
Clear the Citrix cache: Citrix Workspace > Account settings > Reset Citrix Workspace, then sign in again.

## Personal computers
You can use Citrix from a personal computer, but VPN is only allowed on company devices.
