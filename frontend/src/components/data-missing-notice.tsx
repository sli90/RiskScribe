import type { DataAvailability } from "@/lib/types";

const PAGE_COPY = {
  request:
    "The request was understood, but some required records could not be retrieved from the configured database. Continue to Data to review the gap.",
  data:
    "RiskScribe will not invent or substitute evidence. Continue to Page 3 to see where generation stops.",
  chart:
    "No chart, story, layout, or infographic was generated. Return to the request and choose a supported topic, county, or time range.",
} as const;

export function DataMissingNotice({
  availability,
  page,
}: {
  availability: DataAvailability;
  page: keyof typeof PAGE_COPY;
}) {
  return (
    <section
      role="alert"
      aria-live="polite"
      className="flex gap-4 rounded-[10px] border border-[#fecaca] bg-[#fff7f7] px-6 py-5 shadow-[0_1px_3px_rgba(127,29,29,.06)]"
    >
      <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-full bg-[#fee2e2] font-serif text-lg font-bold text-[#b91c1c]">
        !
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div>
          <h2 className="font-serif text-[17px] font-semibold text-[#991b1b]">
            {page === "chart" ? "Generation stopped — data missing" : "Data missing for this request"}
          </h2>
          <p className="mt-1 text-[13px] leading-[1.55] text-[#7f1d1d]">
            {availability.message} {PAGE_COPY[page]}
          </p>
        </div>
        {availability.missingTargets.length > 0 && (
          <ul className="grid gap-2 pt-1">
            {availability.missingTargets.map((target) => (
              <li
                key={target.id}
                className="rounded-lg border border-[#fecaca] bg-white px-3.5 py-2.5"
              >
                <span className="block text-[12.5px] font-semibold text-[#991b1b]">
                  {target.label}
                </span>
                <span className="block text-[12px] leading-[1.45] text-gray-600">
                  {target.reason}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
