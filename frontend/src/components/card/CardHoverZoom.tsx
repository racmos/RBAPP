import { useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { CardImage, type CardShape } from './CardImage';
import styles from './CardHoverZoom.module.css';

/** Width of the enlarged portrait card; a landscape card is as tall as this is wide. */
export const ZOOM_WIDTH = 320;
const ZOOM_LONG_SIDE = Math.round((ZOOM_WIDTH * 88) / 63);
/** Space between the image and the zoom, and between the zoom and the window edge. */
const GAP = 12;
const MARGIN = 8;

type Rect = { left: number; right: number; top: number; bottom: number };
/** Where the zoom is mounted: a modal dialog is in the top layer, so inside it, else the body. */
type Hovered = { rect: Rect; host: Element };
type Size = { width: number; height: number };

/**
 * Where the zoom goes: beside the image (right first, else left), centred on it, always inside
 * the window.
 */
export function zoomPosition(
  rect: Rect,
  viewport: Size,
  size: Size,
): { left: number; top: number } {
  const clamp = (value: number, max: number) => Math.max(MARGIN, Math.min(value, max));
  const right = rect.right + GAP;
  const left = right + size.width <= viewport.width - MARGIN ? right : rect.left - GAP - size.width;
  const top = (rect.top + rect.bottom) / 2 - size.height / 2;
  return {
    left: clamp(left, viewport.width - MARGIN - size.width),
    top: clamp(top, viewport.height - MARGIN - size.height),
  };
}

/** The zoom's size for `shape`, scaled down to fit a small window. */
function zoomSize(shape: CardShape, viewport: Size): Size {
  const full =
    shape === 'landscape'
      ? { width: ZOOM_LONG_SIDE, height: ZOOM_WIDTH }
      : { width: ZOOM_WIDTH, height: ZOOM_LONG_SIDE };
  const scale = Math.min(
    1,
    (viewport.width - 2 * MARGIN) / full.width,
    (viewport.height - 2 * MARGIN) / full.height,
  );
  return { width: full.width * scale, height: full.height * scale };
}

type CardHoverZoomProps = {
  card: Parameters<typeof CardImage>[0]['card'];
  shape?: CardShape;
  className?: string;
  children: ReactNode;
};

/**
 * Shows the card bigger while a mouse rests on its image (owner feedback 2026-12-10 S2, S6).
 * Only on a pointer that can hover; the zoom is decoration in a portal (no layout shift, not
 * announced, not interactive): the card detail shows the same image to everyone.
 */
export function CardHoverZoom({
  card,
  shape = 'portrait',
  className,
  children,
}: CardHoverZoomProps) {
  const canHover = useMediaQuery('(hover: hover)');
  const [hovered, setHovered] = useState<Hovered | null>(null);

  useEffect(() => {
    if (!hovered) return;
    const close = () => setHovered(null);
    window.addEventListener('scroll', close, { capture: true, passive: true });
    return () => window.removeEventListener('scroll', close, { capture: true });
  }, [hovered]);

  let zoom: ReactNode = null;
  if (hovered !== null && canHover) {
    const { rect, host } = hovered;
    const viewport = { width: window.innerWidth, height: window.innerHeight };
    const size = zoomSize(shape, viewport);
    const { left, top } = zoomPosition(rect, viewport, size);
    zoom = createPortal(
      <div
        className={styles.zoom}
        data-testid="card-zoom"
        aria-hidden="true"
        style={{ left, top, width: `${size.width}px`, height: `${size.height}px` }}
      >
        <CardImage card={card} size="full" shape={shape} decorative priority banAnnounce="none" />
      </div>,
      host,
    );
  }

  return (
    <div
      className={[styles.anchor, className].filter(Boolean).join(' ')}
      onMouseEnter={
        canHover
          ? (event) =>
              setHovered({
                rect: event.currentTarget.getBoundingClientRect(),
                host: event.currentTarget.closest('dialog') ?? document.body,
              })
          : undefined
      }
      onMouseLeave={() => setHovered(null)}
    >
      {children}
      {zoom}
    </div>
  );
}
