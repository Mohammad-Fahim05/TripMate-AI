const INR_WHOLE_FORMATTER = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

function parseNumericInr(value: string | number | null | undefined): number {
  if (value === null || value === undefined || value === "") {
    return 0;
  }
  const numeric = typeof value === "number" ? value : Number(String(value).replace(/,/g, "").trim());
  return Number.isFinite(numeric) ? numeric : 0;
}

/** Format an INR Decimal string or number using Indian grouping (e.g., ₹26,450). */
export function formatInr(value: string | number | null | undefined): string {
  return INR_WHOLE_FORMATTER.format(Math.round(parseNumericInr(value)));
}

/** Return formatted min-max range text (e.g., "₹8,613 – ₹11,006"). */
export function formatInrRange(
  minValue: string | number | null | undefined,
  maxValue: string | number | null | undefined
): string {
  return `${formatInr(minValue)} – ${formatInr(maxValue)}`;
}

export interface ActivityFeeDisplay {
  primaryLabel: string;
  foreignNote: string | null;
}

/**
 * Format attraction/activity entry fees for travelers:
 * - Free entries show "Free" instead of "₹0" / "INR 0.00"
 * - Non-null foreign_fee_inr renders a subtle secondary label
 */
export function formatActivityEntryFee(
  groupFeeInr: string | number,
  perPersonFeeInr?: string | number,
  foreignFeeInr?: string | number | null
): ActivityFeeDisplay {
  const groupAmount = parseNumericInr(groupFeeInr);
  const perPersonAmount =
    perPersonFeeInr !== undefined ? parseNumericInr(perPersonFeeInr) : groupAmount;
  const foreignAmount =
    foreignFeeInr !== null && foreignFeeInr !== undefined ? parseNumericInr(foreignFeeInr) : 0;

  if (groupAmount <= 0 || perPersonAmount <= 0) {
    return {
      primaryLabel: "Free",
      foreignNote:
        foreignAmount > 0
          ? `Free for Indian citizens · Foreign nationals: ${formatInr(foreignAmount)}`
          : null,
    };
  }

  return {
    primaryLabel: formatInr(groupAmount),
    foreignNote:
      foreignAmount > 0 && Math.round(foreignAmount) !== Math.round(perPersonAmount)
        ? `Foreign nationals: ${formatInr(foreignAmount)}/person`
        : null,
  };
}
