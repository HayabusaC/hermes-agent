import { LOCAL_CONNECTION_ID } from '@hermes/shared'

import { $firstRunRemoteSetupOpen } from '@/components/shell-modal-hosts'
import { useI18n } from '@/i18n'
import { hostHas } from '@/lib/host-capabilities'
import { probeLocalBackend } from '@/lib/local-backend-probe'
import { confirm } from '@/store/confirm'
import { notifyError } from '@/store/notifications'

export interface LocalDeviceTarget {
  connectionId: string
  label: string
}

/**
 * Gate picking This device on Hermes actually being installed here. Only a
 * click that would start the installer confirms, and it offers Connect to
 * existing inline so the click cannot fall through into runBootstrap. An
 * installed runtime is just another connected gateway: no prompt.
 */
export function useLocalDeviceSwitch() {
  const { t } = useI18n()

  // The install gate lives in the shell-level confirm() host. This hook runs
  // from the sidebar's connection/profile pickers, which unmount at the narrow
  // breakpoint; a dialog owned here would vanish mid-resize.
  const request = async (target: LocalDeviceTarget): Promise<boolean> => {
    // A Webapp tab's `local` is the gateway serving it, not an install on this computer.
    if (target.connectionId !== LOCAL_CONNECTION_ID || hostHas('servingOriginConnection')) {
      return true
    }

    let probe: Awaited<ReturnType<typeof probeLocalBackend>>

    try {
      probe = await probeLocalBackend()
    } catch (error) {
      notifyError(error, t.profiles.switchConnectionFailed(target.label))

      return false
    }

    // Hermes Light has no local runtime: This device can never serve, and there
    // is no installer to offer. Land the click on the remote connect form (the
    // same escape an install prompt offers) instead of a bootstrap that main
    // will refuse.
    if (probe.remoteOnly) {
      $firstRunRemoteSetupOpen.set(true)

      return false
    }

    if (!probe.bootstrapNeeded) {
      return true
    }

    // "Connect to existing" opens the setup flow from the host's secondary
    // action; answering false keeps the picker on This device.
    return confirm({
      confirmLabel: t.profiles.fleet.installDeviceConfirm,
      description: t.profiles.fleet.installDeviceDesc,
      secondaryAction: {
        label: t.profiles.fleet.connectExistingInstead,
        onClick: () => $firstRunRemoteSetupOpen.set(true)
      },
      title: t.profiles.fleet.installDeviceTitle
    })
  }

  return { request }
}
