import './portal-status-bar.css'

import {
  closestCenter,
  type CollisionDetection,
  DndContext,
  type DragEndEvent,
  type KeyboardCoordinateGetter,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors
} from '@dnd-kit/core'
import {
  arrayMove,
  horizontalListSortingStrategy,
  SortableContext,
  sortableKeyboardCoordinates,
  type SortingStrategy,
  useSortable
} from '@dnd-kit/sortable'
import { useStore } from '@nanostores/react'
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router'

import { useApprovalOwnerSync, useFocusedApprovalOwner } from '@/app/shell/approval-owner'
import {
  StatusbarControls,
  StatusbarDragHostContext,
  type StatusbarItem,
  StatusbarItemView,
  StatusbarVisibilityRows
} from '@/app/shell/statusbar-controls'
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuTrigger } from '@/components/ui/context-menu'
import { Tip, TipKeybindLabel } from '@/components/ui/tooltip'
import { $browserShortViewport, $virtualKeyboardOpen } from '@/lib/browser-viewport'
import { ESCAPE_PRIORITY, pushEscapeLayer } from '@/lib/escape-layers'
import { $gateway } from '@/store/gateway'
import { $showsAdvancedChrome } from '@/store/interface-mode'
import { $portalStatusBarOpen, setPortalStatusBarOpen } from '@/store/portal-status-bar'
import { $gatewayState } from '@/store/session'
import { $portalShell } from '@/store/shell-variant'
import {
  $statusbarHiddenIds,
  $statusbarOrder,
  isStatusbarOrderDefault,
  moveStatusbarItems,
  orderStatusbarIds,
  resetStatusbarOrder
} from '@/store/statusbar-prefs'

import { usePortalStatusBarCopy } from './portal-status-bar-copy'

/** The classic statusbar's items that describe the chat being worked in, in the bar's order: where
 *  it runs first, then what the turn is doing, then what it may do unasked.
 *
 *  Fork behaviour (this repo keeps the CLASSIC bar): listed ids come first in this order, then every
 *  other enabled readout follows — see `statusBarItems`. Upstream curates the bar down to this list
 *  and parks the rest in the System popover; side by side, its `plan-usage` and `approval-mode` sit
 *  with ours, and `system-resources` is gone (the resource chip is a plugin contribution now). */
const CHAT_STATUS_IDS: readonly string[] = [
  'gateway-health',
  'workspace-cwd',
  'gateway-switcher',
  'running-timer',
  'context-usage',
  'cache-hit-rate',
  'prompt-cache',
  'tokens-per-second',
  'session-timer',
  'usage-cost',
  'plan-usage',
  'approval-mode',
  'rcrun-jobs'
]

/** The update pills: locked, so never hideable, and closing the bar wherever the rest is moved. */
const TRAILING_STATUS_IDS: readonly string[] = ['version-client', 'version-backend']

/** Items the redesign's own chrome already carries: the popover's header opens the Command Center,
 *  the tool rail the terminal, and the popover's first card is the gateway's health. */
const CARRIED_BY_CHROME = new Set(['command-center', 'terminal'])

/** The frame makes room for the open bar off this attribute (portal-status-bar.css). */
const OPEN_ATTRIBUTE = 'data-portal-status-bar'

/** Must match the phone breakpoint in portal-status-bar.css, which takes the whole bar off screen. */
const BAR_HIDDEN_QUERY = '(max-width: 639.98px), (max-height: 30rem)'

/** Whether the responsive CSS has taken the bar off screen: the phone breakpoint, or a browser's
 *  short-viewport or raised-keyboard signal (lib/browser-viewport.ts). The bar's preference can still
 *  say "open" there, so the System popover has to take over everything the bar would have carried. */
function useBarHiddenByViewport(): boolean {
  const short = useStore($browserShortViewport)
  const keyboard = useStore($virtualKeyboardOpen)

  const [hidden, setHidden] = useState(
    () => typeof window.matchMedia === 'function' && window.matchMedia(BAR_HIDDEN_QUERY).matches
  )

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') {
      return
    }

    const query = window.matchMedia(BAR_HIDDEN_QUERY)
    const sync = () => setHidden(query.matches)

    sync()
    query.addEventListener('change', sync)

    return () => query.removeEventListener('change', sync)
  }, [])

  return hidden || short || keyboard
}

/** The classic approval pill fetches its mode from the statusbar surface, which the redesign only
 *  mounts while the bar is open. Read it here while the bar is collapsed, so the System popover's
 *  pill never sits on its optimistic default. */
function useCollapsedApprovalModeSync(portal: boolean, barOpen: boolean): void {
  const gatewayState = useStore($gatewayState)
  // The active socket is part of the route: a switch to another gateway re-reads the mode.
  const routeIdentity = useStore($gateway)

  useApprovalOwnerSync(useFocusedApprovalOwner(), portal && !barOpen && gatewayState === 'open', routeIdentity)
}

const onBar = (item: StatusbarItem) => !CARRIED_BY_CHROME.has(item.id)

const isTrailing = (item: StatusbarItem) => TRAILING_STATUS_IDS.includes(item.id)

/** The bar's movable items in shipped order: the chat's readouts, then plugins'. The update pills
 *  stay out — they close the bar wherever the rest is moved, so a waiting update is never the chip
 *  a narrow window clips. */
function leadingItems(items: readonly StatusbarItem[], contributed: ReadonlySet<string>): StatusbarItem[] {
  return [
    ...CHAT_STATUS_IDS.flatMap(id => items.filter(item => item.id === id)),
    ...items.filter(item => contributed.has(item.id) && !CHAT_STATUS_IDS.includes(item.id) && !isTrailing(item))
  ]
}

/** The ids the user can arrange, hidden ones included, so a move keeps a hidden chip's place. */
function sortableCandidateIds(items: readonly StatusbarItem[], contributed: ReadonlySet<string>): string[] {
  return [...new Set(leadingItems(items, contributed).map(item => item.id))]
}

/** The classic bar's hide rule: a readout the user switched off stays off. An item without a
 *  toggle is never listed there and always shows; locked ones (the update pills) cannot be hidden.
 *  Fork behaviour — the bar is the CLASSIC bar: every readout the user has enabled shows, in the
 *  same order as before (the chat's own readouts first), and only the two items the new chrome
 *  already carries (Command Center, the terminal) stay out of it; gateway health is back on the
 *  bottom bar in this fork so the full gateway/system menu stays one click away. Upstream curates
 *  the bar down to CHAT_STATUS_IDS and parks the rest in the System popover; this fork is watched
 *  through those readouts, so they belong on the bar.
 *
 *  A readout with no value yet renders its `—` placeholder rather than disappearing: the hook
 *  documents that contract ("opted in means a placeholder until the first cached turn reports, not
 *  a vanished item"), and dropping it here made an enabled toggle look like a lost one.
 *
 *  The rest are laid out in the user's saved `order` (store/statusbar-prefs.ts). */
export function statusBarItems(
  items: readonly StatusbarItem[],
  _contributed: ReadonlySet<string>,
  hiddenIds: readonly string[] = [],
  order: readonly string[] = []
): StatusbarItem[] {
  const shown = items.filter(
    item =>
      !item.hidden &&
      (item.lockedVisible || !item.toggleLabel || !hiddenIds.includes(item.id)) &&
      !CARRIED_BY_CHROME.has(item.id)
  )

  const byId = new Map(shown.map(item => [item.id, item]))
  // Chat's own readouts keep their shipped lead; every other enabled readout follows the user's
  // saved order; the locked update pills close the bar wherever the rest was moved.
  const movable = orderStatusbarIds(
    [...byId.keys()].filter(id => !TRAILING_STATUS_IDS.includes(id)),
    order
  )

  return [
    ...CHAT_STATUS_IDS.flatMap(id => (byId.has(id) ? [byId.get(id)!] : [])),
    ...movable.filter(id => !CHAT_STATUS_IDS.includes(id)).map(id => byId.get(id)!),
    ...TRAILING_STATUS_IDS.flatMap(id => (byId.has(id) ? [byId.get(id)!] : []))
  ]
}

/** Everything else the classic bar held; the bar's own items too while it is collapsed, so
 *  collapsing it never strands a readout. */
export function systemStatusItems(
  items: readonly StatusbarItem[],
  _contributed: ReadonlySet<string>,
  barOpen: boolean
): StatusbarItem[] {
  // With the bar carrying every non-chrome readout, the popover holds what the collapsed bar
  // would otherwise hide — and nothing while the bar is open.
  return items.filter(item => !CARRIED_BY_CHROME.has(item.id) && !barOpen)
}

/** Whether the open bar's frame owns the right-click menu root. The frame must stay the trigger —
 *  chips, the gaps between them and the toggle are one target, and the bar can end up with no
 *  chips at all — while the strip is the only place that knows what can be toggled, so it renders
 *  the menu's content. */
const PortalStatusBarMenuContext = createContext(false)

/** The bar's frame, mounted once by the rail: the chips it is handed while open, and its toggle.
 *  Portalled to the body so it stands in the canvas under the workspace frame on every page. */
export function PortalStatusBar({ children }: { children?: ReactNode }) {
  const portal = useStore($portalShell)
  const advanced = useStore($showsAdvancedChrome)
  const open = useStore($portalStatusBarOpen)
  const shown = portal && advanced
  const effectiveOpen = shown && open
  const copy = usePortalStatusBarCopy()
  const label = open ? copy.collapse : copy.open

  useCollapsedApprovalModeSync(portal, effectiveOpen)

  useEffect(() => {
    const root = document.documentElement

    root.toggleAttribute(OPEN_ATTRIBUTE, effectiveOpen)

    return () => root.removeAttribute(OPEN_ATTRIBUTE)
  }, [effectiveOpen])

  if (!shown) {
    return null
  }

  const frame = (
    <div data-modal-inert="" data-open={open || undefined} data-slot="portal-status-bar">
      <PortalStatusBarMenuContext.Provider value={open}>{children}</PortalStatusBarMenuContext.Provider>
      <Tip label={<TipKeybindLabel actionId="view.toggleStatusbar" text={label} />}>
        <button
          aria-expanded={open}
          aria-label={label}
          data-slot="portal-status-bar-toggle"
          onClick={() => setPortalStatusBarOpen(!open)}
          type="button"
        >
          <span aria-hidden />
        </button>
      </Tip>
    </div>
  )

  return createPortal(
    // Collapsed, the bar is just its toggle: there is no strip to publish what the menu would
    // edit, so the menu waits for the bar to open. Open, the whole frame is the target.
    open ? (
      <ContextMenu>
        <ContextMenuTrigger asChild>{frame}</ContextMenuTrigger>
      </ContextMenu>
    ) : (
      frame
    ),
    document.body
  )
}

// A chip that draws nothing now keeps its place in the order as an empty box. A move leaves these boxes out
// everywhere: as a target, in the preview's gaps, and in the steps of the arrow keys.
const drawnChipCollision: CollisionDetection = args =>
  closestCenter({
    ...args,
    droppableContainers: args.droppableContainers.filter(({ id }) => args.droppableRects.get(id)?.width)
  })

const drawnChipStrategy: SortingStrategy = args => {
  const drawn = args.rects.flatMap((rect, index) => (rect?.width ? [index] : []))
  const index = drawn.indexOf(args.index)

  return index < 0
    ? null
    : horizontalListSortingStrategy({
        ...args,
        activeIndex: drawn.indexOf(args.activeIndex),
        index,
        overIndex: drawn.indexOf(args.overIndex),
        rects: drawn.map(at => args.rects[at])
      })
}

/** Centers the lifted chip on the next drawn one: the target is found by centers, so chips of any width take turns. */
const drawnChipCoordinates: KeyboardCoordinateGetter = (event, args) => {
  if (event.code !== 'ArrowLeft' && event.code !== 'ArrowRight') {
    return sortableKeyboardCoordinates(event, args)
  }

  event.preventDefault()

  const { collisionRect, droppableRects, over } = args.context
  const chips = [...droppableRects].filter(([, rect]) => rect.width > 0).sort((a, b) => a[1].left - b[1].left)
  const at = chips.findIndex(([id]) => id === over?.id)
  const target = at < 0 ? undefined : chips[at + (event.code === 'ArrowRight' ? 1 : -1)]?.[1]

  return target && collisionRect
    ? { x: target.left + (target.width - collisionRect.width) / 2, y: target.top }
    : undefined
}

/** One chip on the bar, in the box the bar lays out. A sortable chip is its own keyboard stop for
 *  the move (Space lifts it, arrows carry it, Space drops it, Escape puts it back). Only a press or
 *  key aimed at the box itself starts a move: Space on the chip's own button is that button's, and a
 *  click that does not travel past the pointer's activation distance stays a click.
 *
 *  The press arms in the capture phase, before the chip's own element sees it: a menu chip's Radix
 *  trigger cancels its pointerdown, and dnd-kit ignores a cancelled one. A press inside a menu the
 *  chip portalled to the body still bubbles here through React, so it must land in the box's DOM. */
function SortableStatusChip({
  children,
  item,
  onPress
}: {
  children: ReactNode
  item: StatusbarItem
  onPress: () => void
}) {
  const { attributes, isDragging, listeners, setNodeRef, transform, transition } = useSortable({ id: item.id })

  return (
    <div
      {...attributes}
      aria-label={item.toggleLabel ?? item.title ?? item.id}
      data-dragging={isDragging || undefined}
      data-slot="portal-status-bar-chip"
      data-status-item={item.id}
      onKeyDown={event => {
        if (event.target === event.currentTarget) {
          listeners?.onKeyDown?.(event)
        }
      }}
      onPointerDownCapture={event => {
        if (event.target instanceof Node && event.currentTarget.contains(event.target)) {
          onPress()
          listeners?.onPointerDown?.(event)
        }
      }}
      ref={setNodeRef}
      style={{
        // A row: the lifted chip travels on x only.
        transform: transform ? `translate3d(${transform.x}px, 0, 0)` : undefined,
        transition: isDragging ? undefined : transition
      }}
    >
      {children}
    </div>
  )
}

function StaticStatusChip({ children, item }: { children: ReactNode; item: StatusbarItem }) {
  return (
    <div data-slot="portal-status-bar-chip" data-status-item={item.id}>
      {children}
    </div>
  )
}

/** The open bar's chips, rendered where the status data lives. */
export function PortalStatusBarItems(props: { contributed: ReadonlySet<string>; items: readonly StatusbarItem[] }) {
  const navigate = useNavigate()
  const hiddenIds = useStore($statusbarHiddenIds)
  const order = useStore($statusbarOrder)
  const inFrameMenu = useContext(PortalStatusBarMenuContext)
  const copy = usePortalStatusBarCopy()
  // Escape during a move cancels the move and nothing under it (lib/escape-layers.ts).
  const releaseEscape = useRef<(() => void) | null>(null)
  // Whether the latest press on a chip became a drag: a menu chip opens on release only if not.
  const pressDragged = useRef(false)
  const dragHost = useMemo(() => ({ pressBecameDrag: () => pressDragged.current }), [])

  // A small travel before a press becomes a move, so a click still opens a chip's popover or runs it.
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: drawnChipCoordinates })
  )

  useEffect(
    () => () => {
      releaseEscape.current?.()
      releaseEscape.current = null
    },
    []
  )

  // dnd-kit's pointer sensor cancels on the Escape keydown at the document, before that keydown
  // reaches the window handlers of the layers under the move, so the move keeps its escape layer
  // until the event is done (a task later, not a microtask, which can run between listeners).
  const endMove = () => {
    const release = releaseEscape.current

    releaseEscape.current = null

    if (release) {
      window.setTimeout(release, 0)
    }
  }

  const startMove = () => {
    endMove()
    pressDragged.current = true

    const releaseLayer = pushEscapeLayer(ESCAPE_PRIORITY.drag)

    // Marks the Escape handled for the layers that honour `defaultPrevented` (Radix's dismiss
    // included) without stopping it, so the sensors still see it and cancel the move.
    const claimEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
      }
    }

    window.addEventListener('keydown', claimEscape, true)
    releaseEscape.current = () => {
      window.removeEventListener('keydown', claimEscape, true)
      releaseLayer()
    }
  }

  const shown = statusBarItems(props.items, props.contributed, hiddenIds, order)
  const sortable = shown.filter(item => !isTrailing(item))
  const sortableIds = sortable.map(item => item.id)

  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    endMove()

    if (!over || active.id === over.id) {
      return
    }

    const from = sortableIds.indexOf(String(active.id))
    const to = sortableIds.indexOf(String(over.id))

    if (from >= 0 && to >= 0) {
      moveStatusbarItems(sortableCandidateIds(props.items, props.contributed), arrayMove(sortableIds, from, to))
    }
  }

  // `statusBarItems` has already dropped hidden readouts, so the menu lists the raw candidates
  // instead: a hidden one has to be there to be switched back on. Waiting readouts stay listed
  // too — their toggle does not depend on a value having arrived.
  const toggleItems = props.items.filter(item => !item.hidden && item.toggleLabel && onBar(item))

  const menu = (
    <ContextMenuContent className="w-52">
      <StatusbarVisibilityRows hiddenIds={hiddenIds} items={toggleItems} />
      {/* Its own row: the show/hide reset is shared with the classic bar, which has no order. */}
      <ContextMenuItem
        disabled={isStatusbarOrderDefault(order)}
        onSelect={event => {
          event.preventDefault()
          resetStatusbarOrder()
        }}
      >
        <span className="truncate">{copy.resetOrder}</span>
      </ContextMenuItem>
    </ContextMenuContent>
  )

  const chips = (
    <div data-slot="portal-status-bar-items">
      <DndContext
        accessibility={{ screenReaderInstructions: { draggable: copy.reorderInstructions } }}
        collisionDetection={drawnChipCollision}
        onDragCancel={endMove}
        onDragEnd={handleDragEnd}
        onDragStart={startMove}
        sensors={sensors}
      >
        <SortableContext items={sortableIds} strategy={drawnChipStrategy}>
          <StatusbarDragHostContext.Provider value={dragHost}>
            {sortable.map(item => (
              <SortableStatusChip
                item={item}
                key={item.id}
                onPress={() => {
                  pressDragged.current = false
                }}
              >
                <StatusbarItemView item={item} navigate={navigate} />
              </SortableStatusChip>
            ))}
          </StatusbarDragHostContext.Provider>
        </SortableContext>
      </DndContext>
      {shown.filter(isTrailing).map(item => (
        <StaticStatusChip item={item} key={item.id}>
          <StatusbarItemView item={item} navigate={navigate} />
        </StaticStatusChip>
      ))}
      {inFrameMenu && menu}
    </div>
  )

  // In the bar the frame is the target, so its toggle and empty space reach the menu even when
  // every chip is hidden. Standalone (a test, another surface) the strip is its own target.
  return inFrameMenu ? (
    chips
  ) : (
    <ContextMenu>
      <ContextMenuTrigger asChild>{chips}</ContextMenuTrigger>
      {menu}
    </ContextMenu>
  )
}

/** The System popover's rows under the machine card: what the classic bar held that the open status
 *  bar does not show. While the preference is open but the responsive CSS has taken the bar off
 *  screen, the bar's own items join them: there is no other pointer path to that readout. */
export function PortalSystemStatus(props: { contributed: ReadonlySet<string>; items: readonly StatusbarItem[] }) {
  const advanced = useStore($showsAdvancedChrome)
  const open = useStore($portalStatusBarOpen)
  const hiddenByViewport = useBarHiddenByViewport()

  return (
    <div data-slot="portal-system-status">
      <StatusbarControls
        items={systemStatusItems(props.items, props.contributed, advanced && open && !hiddenByViewport)}
        sidebar
      />
    </div>
  )
}
