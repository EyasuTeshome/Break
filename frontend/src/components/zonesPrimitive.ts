import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  PrimitivePaneViewZOrder,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from "lightweight-charts";
import type { Zone } from "../types";

type CanvasRenderingTarget2D = Parameters<IPrimitivePaneRenderer["draw"]>[0];

/**
 * Series primitive that paints S/R zones as translucent horizontal bands
 * behind the candles. Opacity scales with zone strength.
 */
export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  private zones: Zone[] = [];
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly view: IPrimitivePaneView;

  constructor() {
    const self = this;
    const renderer: IPrimitivePaneRenderer = {
      draw() {},
      drawBackground(target: CanvasRenderingTarget2D) {
        self.paint(target);
      },
    };
    this.view = {
      zOrder: (): PrimitivePaneViewZOrder => "bottom",
      renderer: () => renderer,
    };
  }

  attached({ series, requestUpdate }: SeriesAttachedParameter<Time>) {
    this.series = series as ISeriesApi<SeriesType>;
    this.requestUpdate = requestUpdate;
  }

  detached() {
    this.series = null;
    this.requestUpdate = null;
  }

  setZones(zones: Zone[]) {
    this.zones = zones;
    this.requestUpdate?.();
  }

  paneViews() {
    return [this.view];
  }

  private paint(target: CanvasRenderingTarget2D) {
    const series = this.series;
    if (!series) return;
    target.useBitmapCoordinateSpace(({ context: ctx, bitmapSize, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      for (const z of this.zones) {
        const yTop = series.priceToCoordinate(z.high);
        const yBot = series.priceToCoordinate(z.low);
        if (yTop == null || yBot == null) continue;
        const top = Math.round(Math.min(yTop, yBot) * vr);
        const h = Math.max(2, Math.round(Math.abs(yBot - yTop) * vr));
        const rgb = z.kind === "support" ? "16, 185, 129" : "244, 63, 94";
        const alpha = 0.07 + 0.18 * (z.strength / 100);
        ctx.fillStyle = `rgba(${rgb}, ${alpha})`;
        ctx.fillRect(0, top, bitmapSize.width, h);
        ctx.fillStyle = `rgba(${rgb}, 0.55)`;
        ctx.fillRect(0, top, bitmapSize.width, Math.max(1, Math.round(vr)));
        ctx.fillRect(0, top + h - Math.max(1, Math.round(vr)), bitmapSize.width, Math.max(1, Math.round(vr)));
        ctx.font = `${Math.round(10 * vr)}px ui-monospace, monospace`;
        ctx.fillStyle = `rgba(${rgb}, 0.95)`;
        ctx.textBaseline = "top";
        const label = `${z.kind === "support" ? "S" : "R"} ${z.strength.toFixed(0)}  ·  ${z.touches}t/${z.rejections}r`;
        ctx.fillText(label, Math.round(6 * hr), top + Math.round(2 * vr));
      }
    });
  }
}
