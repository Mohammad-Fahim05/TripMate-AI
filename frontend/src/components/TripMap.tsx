import L from "leaflet";
import { useEffect, useRef } from "react";
import type { ValidatedHotelPlan, ValidatedItineraryPlan } from "../types/trip";

interface TripMapProps {
  hotel: ValidatedHotelPlan;
  itinerary: ValidatedItineraryPlan;
}

const DAY_COLORS = ["#EEC41E", "#38424D", "#0EA5E9", "#10B981", "#F97316", "#8B5CF6"];

export function TripMap({ hotel, itinerary }: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    let map: L.Map | null = null;
    try {
      map = L.map(el, { zoomControl: true }).setView([hotel.latitude, hotel.longitude], 12);

      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 18,
      }).addTo(map);

      const points: L.LatLngExpression[] = [[hotel.latitude, hotel.longitude]];

      L.circleMarker([hotel.latitude, hotel.longitude], {
        radius: 9,
        color: "#38424D",
        fillColor: "#EEC41E",
        fillOpacity: 0.95,
        weight: 3,
      })
        .bindPopup(`<strong>Stay:</strong> ${hotel.name} (${hotel.neighborhood})`)
        .addTo(map);

      itinerary.days.forEach((day) => {
        const color = DAY_COLORS[(day.day_number - 1) % DAY_COLORS.length];
        const dayPoints: L.LatLngExpression[] = [[hotel.latitude, hotel.longitude]];

        day.slots.forEach((slot) => {
          const coord: L.LatLngExpression = [slot.latitude, slot.longitude];
          points.push(coord);
          dayPoints.push(coord);

          const textColor = color === "#EEC41E" ? "#38424D" : "#fff";
          const icon = L.divIcon({
            className: "tripmate-day-marker",
            html: `<span style="display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:9999px;background:${color};color:${textColor};font-size:11px;font-weight:700;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.3);">D${day.day_number}</span>`,
            iconSize: [24, 24],
            iconAnchor: [12, 12],
          });

          L.marker(coord, { icon })
            .bindPopup(
              `<strong>Day ${day.day_number}:</strong> ${slot.name} (${slot.start_hour}:00–${slot.end_hour}:00)`
            )
            .addTo(map as L.Map);
        });

        if (dayPoints.length > 1) {
          L.polyline(dayPoints, { color, weight: 2.5, opacity: 0.75, dashArray: "6 4" }).addTo(
            map as L.Map
          );
        }
      });

      if (points.length > 1) {
        map.fitBounds(L.latLngBounds(points), { padding: [32, 32] });
      }
    } catch {
      // Non-layout environments (e.g., jsdom) safely skip canvas/tile rendering
    }

    return () => {
      if (map) {
        try {
          map.remove();
        } catch {
          // Ignore teardown errors in non-layout environments such as jsdom
        }
      }
    };
  }, [hotel, itinerary]);

  return (
    <div className="no-print rounded-2xl border border-slate-100 bg-white p-6 shadow-traveland-card">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h3 className="text-lg font-bold text-[#38424D]">Interactive Trip Map</h3>
          <p className="text-xs text-[#747E88]">
            Hotel stay and daily grounded attractions (© OpenStreetMap contributors)
          </p>
        </div>
      </div>
      <div
        ref={containerRef}
        role="region"
        aria-label={`Interactive trip map showing ${hotel.name} in ${hotel.neighborhood} and attractions for ${itinerary.days.length} day itinerary`}
        className="h-72 w-full overflow-hidden rounded-xl border border-slate-200 bg-[#F9FAFB] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
      />
    </div>
  );
}
