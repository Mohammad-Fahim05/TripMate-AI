import L from "leaflet";
import { useEffect, useMemo, useRef } from "react";
import type { ValidatedHotelPlan, ValidatedItineraryPlan } from "../types/trip";

interface TripMapProps {
  hotel: ValidatedHotelPlan;
  itinerary: ValidatedItineraryPlan;
}

const DAY_COLORS = ["#EEC41E", "#38424D", "#0EA5E9", "#10B981", "#F97316", "#8B5CF6"];

function isValidCoord(lat: unknown, lng: unknown): lat is number {
  return (
    typeof lat === "number" &&
    typeof lng === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    !(lat === 0 && lng === 0) &&
    Math.abs(lat) <= 90 &&
    Math.abs(lng) <= 180
  );
}

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fitMapToPoints(map: L.Map, points: [number, number][]): void {
  map.invalidateSize();
  if (points.length > 1) {
    map.fitBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 14 });
  } else if (points.length === 1) {
    map.setView(points[0], 13);
  }
}

export function TripMap({ hotel, itinerary }: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  const validPoints = useMemo(() => {
    const coords: [number, number][] = [];
    if (isValidCoord(hotel.latitude, hotel.longitude)) {
      coords.push([hotel.latitude, hotel.longitude]);
    }
    for (const day of itinerary.days) {
      for (const slot of day.slots) {
        if (isValidCoord(slot.latitude, slot.longitude)) {
          coords.push([slot.latitude, slot.longitude]);
        }
      }
    }
    return coords;
  }, [hotel.latitude, hotel.longitude, itinerary.days]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || validPoints.length === 0) {
      return;
    }

    let map: L.Map | null = null;
    let rafId: number | null = null;
    let resizeObserver: ResizeObserver | null = null;

    try {
      const center = validPoints[0];
      map = L.map(el, { zoomControl: true }).setView(center, 12);

      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 18,
      }).addTo(map);

      const hasValidHotel = isValidCoord(hotel.latitude, hotel.longitude);
      if (hasValidHotel) {
        const hotelCoord: [number, number] = [hotel.latitude, hotel.longitude];
        const hotelIcon = L.divIcon({
          className: "tripmate-hotel-marker",
          html: `<span style="display:inline-flex;align-items:center;justify-content:center;padding:2px 7px;height:26px;border-radius:9999px;background:#38424D;color:#EEC41E;font-size:11px;font-weight:800;border:2px solid #EEC41E;box-shadow:0 2px 8px rgba(0,0,0,0.35);white-space:nowrap;">STAY</span>`,
          iconSize: [44, 26],
          iconAnchor: [22, 13],
        });
        L.marker(hotelCoord, { icon: hotelIcon, zIndexOffset: 500 })
          .bindPopup(
            `<strong>Stay:</strong> ${escapeHtml(hotel.name)} (${escapeHtml(hotel.neighborhood)})`
          )
          .addTo(map);
      }

      let stopIndex = 0;
      itinerary.days.forEach((day) => {
        const color = DAY_COLORS[(day.day_number - 1) % DAY_COLORS.length];
        const dayPoints: [number, number][] = hasValidHotel
          ? [[hotel.latitude, hotel.longitude]]
          : [];

        day.slots.forEach((slot) => {
          if (!isValidCoord(slot.latitude, slot.longitude)) {
            return;
          }
          stopIndex += 1;
          const coord: [number, number] = [slot.latitude, slot.longitude];
          dayPoints.push(coord);

          const textColor = color === "#EEC41E" ? "#38424D" : "#fff";
          const icon = L.divIcon({
            className: "tripmate-day-marker",
            html: `<span style="display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:9999px;background:${color};color:${textColor};font-size:11px;font-weight:800;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.32);">${stopIndex}</span>`,
            iconSize: [26, 26],
            iconAnchor: [13, 13],
          });

          L.marker(coord, { icon })
            .bindPopup(
              `<strong>#${stopIndex} · Day ${day.day_number}:</strong> ${escapeHtml(slot.name)} (${slot.start_hour}:00–${slot.end_hour}:00)`
            )
            .addTo(map as L.Map);
        });

        if (dayPoints.length > 1) {
          L.polyline(dayPoints, { color, weight: 2.5, opacity: 0.75, dashArray: "6 4" }).addTo(
            map as L.Map
          );
        }
      });

      fitMapToPoints(map, validPoints);
      if (typeof requestAnimationFrame === "function") {
        rafId = requestAnimationFrame(() => {
          if (map) {
            try {
              fitMapToPoints(map, validPoints);
            } catch {
              // Ignore teardown/layout errors in headless environments
            }
          }
        });
      }
      if (typeof ResizeObserver === "function") {
        resizeObserver = new ResizeObserver(() => {
          if (map) {
            try {
              fitMapToPoints(map, validPoints);
            } catch {
              // Ignore layout observer errors
            }
          }
        });
        resizeObserver.observe(el);
      }
    } catch {
      // Non-layout environments (e.g., jsdom) safely skip canvas/tile rendering
    }

    return () => {
      if (rafId !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(rafId);
      }
      if (resizeObserver) {
        resizeObserver.disconnect();
      }
      if (map) {
        try {
          map.remove();
        } catch {
          // Ignore teardown errors in non-layout environments such as jsdom
        }
      }
    };
  }, [hotel, itinerary, validPoints]);

  return (
    <div className="no-print rounded-2xl border border-slate-100 bg-white p-6 shadow-traveland-card">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-lg font-bold text-[#38424D]">Interactive Trip Map</h3>
          <p className="text-xs text-[#747E88]">
            Hotel stay and daily grounded attractions (© OpenStreetMap contributors)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] font-semibold">
          <span className="inline-flex items-center rounded-full border border-[#EEC41E] bg-[#38424D] px-2.5 py-0.5 text-[#EEC41E]">
            STAY
          </span>
          {itinerary.days.map((day) => {
            const color = DAY_COLORS[(day.day_number - 1) % DAY_COLORS.length];
            const textColor = color === "#EEC41E" ? "#38424D" : "#FFFFFF";
            return (
              <span
                key={day.day_number}
                style={{ backgroundColor: color, color: textColor }}
                className="inline-flex items-center rounded-full px-2.5 py-0.5"
              >
                Day {day.day_number}
              </span>
            );
          })}
        </div>
      </div>

      {validPoints.length === 0 ? (
        <div className="flex h-72 w-full items-center justify-center rounded-xl border border-slate-200 bg-[#F9FAFB] px-4 text-center text-xs text-[#747E88]">
          No valid map coordinates available for this trip stay or activities.
        </div>
      ) : (
        <div
          ref={containerRef}
          role="region"
          aria-label={`Interactive trip map showing ${hotel.name} in ${hotel.neighborhood} and attractions for ${itinerary.days.length} day itinerary`}
          className="h-72 w-full overflow-hidden rounded-xl border border-slate-200 bg-[#F9FAFB] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
        />
      )}
    </div>
  );
}
