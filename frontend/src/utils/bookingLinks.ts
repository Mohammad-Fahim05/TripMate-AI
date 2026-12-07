export function buildTransportBookingUrl(params: {
  mode: "flight";
  originCity: string;
  destinationCity: string;
  startDate: string;
}): string {
  const { originCity, destinationCity, startDate } = params;
  const query = new URLSearchParams({
    q: `Flights from ${originCity} to ${destinationCity} on ${startDate}`,
  });
  return `https://www.google.com/travel/flights?${query.toString()}`;
}

export function buildHotelBookingUrl(params: {
  hotelName: string;
  city: string;
  startDate: string;
  endDate: string;
  travelers: number;
}): string {
  const query = new URLSearchParams({
    ss: `${params.hotelName} ${params.city}`.trim(),
    checkin: params.startDate,
    checkout: params.endDate,
    group_adults: String(Math.max(1, params.travelers)),
  });
  return `https://www.booking.com/searchresults.html?${query.toString()}`;
}
