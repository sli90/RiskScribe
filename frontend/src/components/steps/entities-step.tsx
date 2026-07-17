"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type { EntityFields, RequestType } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";

const LAYER_OPTIONS = [
  "land_cover_distribution",
  "rainfall",
  "rainfall_forecast",
  "flood_history",
  "flood_risk",
  "county_boundary",
];

export function EntitiesStep() {
  const { entities, setEntities, confirmEntitiesAndRun } = useWizardStore();

  if (!entities) {
    return (
      <StepShell stepId="entities" hideContinue>
        <p className="text-sm text-slate-500">Parse a request first.</p>
      </StepShell>
    );
  }

  const update = <K extends keyof EntityFields>(key: K, value: EntityFields[K]) => {
    setEntities({ ...entities, [key]: value });
  };

  const toggleLayer = (layer: string) => {
    const has = entities.dataLayers.includes(layer);
    update(
      "dataLayers",
      has
        ? entities.dataLayers.filter((l) => l !== layer)
        : [...entities.dataLayers, layer],
    );
  };

  return (
    <StepShell
      stepId="entities"
      continueLabel="Confirm & retrieve data"
      onContinue={confirmEntitiesAndRun}
    >
      <Card>
        <CardHeader>
          <CardTitle>Confirm extracted fields</CardTitle>
          <CardDescription>
            Review or correct entities before generation. LLM proposals are only
            accepted after vocabulary and gazetteer checks (mocked here).
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <div>
            <Label htmlFor="topic">Topic / hazard</Label>
            <Input
              id="topic"
              value={entities.topic}
              onChange={(e) => update("topic", e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="location">Location</Label>
            <Input
              id="location"
              value={entities.location}
              onChange={(e) => update("location", e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="county">County</Label>
            <Input
              id="county"
              value={entities.county ?? ""}
              onChange={(e) => update("county", e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="state">State / FIPS</Label>
            <div className="flex gap-2">
              <Input
                id="state"
                value={entities.state ?? ""}
                onChange={(e) => update("state", e.target.value)}
                className="flex-1"
              />
              <Input
                aria-label="FIPS"
                value={entities.fips ?? ""}
                onChange={(e) => update("fips", e.target.value)}
                className="w-28"
                placeholder="FIPS"
              />
            </div>
          </div>
          <div>
            <Label htmlFor="requestType">Request type</Label>
            <Select
              id="requestType"
              value={entities.requestType}
              onChange={(e) => update("requestType", e.target.value as RequestType)}
            >
              <option value="warning">warning</option>
              <option value="comparison">comparison</option>
              <option value="status">status</option>
              <option value="brief">brief</option>
            </Select>
          </div>
          <div>
            <Label htmlFor="timeScope">Time scope</Label>
            <Input
              id="timeScope"
              value={entities.timeScope}
              onChange={(e) => update("timeScope", e.target.value)}
            />
          </div>
          <div className="sm:col-span-2">
            <Label htmlFor="audience">Audience / purpose</Label>
            <Input
              id="audience"
              value={entities.audience}
              onChange={(e) => update("audience", e.target.value)}
            />
          </div>
          <div className="sm:col-span-2">
            <Label>Preferred data layers</Label>
            <div className="mt-1 flex flex-wrap gap-2">
              {LAYER_OPTIONS.map((layer) => {
                const active = entities.dataLayers.includes(layer);
                return (
                  <button
                    key={layer}
                    type="button"
                    onClick={() => toggleLayer(layer)}
                    className={
                      active
                        ? "rounded-full bg-teal-700 px-3 py-1 text-xs font-medium text-white"
                        : "rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600 ring-1 ring-slate-200 hover:bg-slate-200"
                    }
                  >
                    {layer}
                  </button>
                );
              })}
            </div>
          </div>
        </CardContent>
      </Card>
    </StepShell>
  );
}
