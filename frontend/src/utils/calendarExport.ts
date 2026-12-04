import type { FinalTripPlanPayload } from "../types/trip";

function padTwo(value: number): string {
  return String(Math.max(0, Math.floor(value))).padStart(2, "0");
}

function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

function formatIcsDateTime(isoDate: string, hour: number): string {
  const compactDate = isoDate.replace(/-/g, "");
  return `${compactDate}T${padTwo(hour)}0000`;
}

function formatUtcStamp(now: Date = new Date()): string {
  return (
    `${now.getUTCFullYear()}${padTwo(now.getUTCMonth() + 1)}${padTwo(now.getUTCDate())}` +
    `T${padTwo(now.getUTCHours())}${padTwo(now.getUTCMinutes())}${padTwo(now.getUTCSeconds())}Z`
  );
}

/** Build an RFC 5545 .ics calendar payload directly from scheduled itinerary day slots. */
export function buildTripIcsContent(plan: FinalTripPlanPayload, now: Date = new Date()): string {
  const dtStamp = formatUtcStamp(now);
  const lines: string[] = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//TripMate AI//Itinerary Export//EN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(`${plan.origin_city_name} to ${plan.destination_city_name}`)}`,
  ];

  for (const day of plan.itinerary.days) {
    for (const slot of day.slots) {
      const uid = `tripmate-d${day.day_number}-${slot.attraction_record_id}-${day.trip_date}@tripmate.ai`;
      const descParts = [
        slot.narrative || slot.activity_note,
        slot.contextual_tip ? `Tip: ${slot.contextual_tip}` : "",
        `Day ${day.day_number} of ${plan.destination_city_name} trip (${slot.provenance}).`,
      ].filter(Boolean);

      lines.push(
        "BEGIN:VEVENT",
        `UID:${uid}`,
        `DTSTAMP:${dtStamp}`,
        `DTSTART:${formatIcsDateTime(day.trip_date, slot.start_hour)}`,
        `DTEND:${formatIcsDateTime(day.trip_date, slot.end_hour)}`,
        `SUMMARY:${escapeIcsText(`${slot.name} (${plan.destination_city_name})`)}`,
        `LOCATION:${escapeIcsText(`${slot.neighborhood}, ${plan.destination_city_name}`)}`,
        `DESCRIPTION:${escapeIcsText(descParts.join(" "))}`,
        "END:VEVENT"
      );
    }
  }

  lines.push("END:VCALENDAR", "");
  return lines.join("\r\n");
}

function slugifyFilePart(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/** Generate and trigger a browser download of the trip itinerary as an .ics file. */
export function downloadTripIcs(plan: FinalTripPlanPayload): string {
  const icsContent = buildTripIcsContent(plan);
  const filename = `tripmate-${slugifyFilePart(plan.origin_city_name)}-${slugifyFilePart(plan.destination_city_name)}-${plan.start_date}.ics`;
  const blob = new Blob([icsContent], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
  return filename;
}
