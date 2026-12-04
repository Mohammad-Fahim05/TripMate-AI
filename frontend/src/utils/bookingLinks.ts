export function buildTransportBookingUrl(params: {
  mode: "train" | "bus" | "cab" | "flight";
  originCity: string;
  destinationCity: string;
  startDate: string;
}): string {
  const { mode, originCity, destinationCity, startDate } = params;

  if (mode === "train") {
    return "https://www.irctc.co.in/nget/train-search";
  }

  if (mode === "flight") {
    const query = new URLSearchParams({
      q: `Flights from ${originCity} to ${destinationCity} on ${startDate}`,
    });
    return `https://www.google.com/travel/flights?${query.toString()}`;
  }

  if (mode === "bus") {
    const query = new URLSearchParams({
      from: originCity,
      to: destinationCity,
      date: startDate,
    });
    return `https://www.makemytrip.com/bus-tickets/?${query.toString()}`;
  }

  const cabQuery = new URLSearchParams({
    from: originCity,
    to: destinationCity,
    date: startDate,
  });
  return `https://www.makemytrip.com/cabs/?${cabQuery.toString()}`;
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
