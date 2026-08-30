"use client";

import { useEffect } from "react";
import { Loader2 } from "lucide-react";
import { StepHeading } from "@/components/layout/step-heading";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { EXAMPLE_PROMPTS } from "@/lib/mock-api";
import type { EntityFields } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";

const REQUEST_TYPES: EntityFields["requestType"][] = [
  "Planning brief",
  "Public warning",
  "Comparison",
  "Status",
];
const TIME_SCOPES = ["Static baseline", "Current", "Tomorrow", "Last 30 days", "Last year", "Historical"];
const AUDIENCES = ["Public planning", "Public briefing", "Public warning", "Emergency managers", "Planning brief"];

const DRAFT_KEY = "clearvis-draft";

export function RequestScreen() {
  const {
    request,
    setRequest,
    entities,
    setEntities,
    submitRequest,
    retrieveData,
    loading,
    error,
  } = useWizardStore();

  useEffect(() => {
    if (request) return;
    try {
      const draft = localStorage.getItem(DRAFT_KEY);
      if (draft) {
        const parsed = JSON.parse(draft);
        if (parsed.request) setRequest(parsed.request);
        if (parsed.entities) setEntities(parsed.entities);
      }
    } catch {
      // ignore corrupt draft
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function saveDraft() {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({ request, entities }));
    } catch {
      // storage unavailable
    }
  }

  function patch(partial: Partial<EntityFields>) {
    if (!entities) return;
    setEntities({ ...entities, ...partial });
  }

  return (
    <div>
      <StepHeading
        step={1}
        title="Define your request"
        subtitle="Describe the required fact scope. ClearVis will parse parameters and detect core metadata fields."
      />

      <Card className="mb-6">
        <CardContent>
          <p className="mb-2 text-sm font-semibold text-gray-900">Research Request Prompt</p>
          <Textarea
            className="min-h-[140px] bg-gray-50"
            value={request}
            onChange={(e) => setRequest(e.target.value)}
            placeholder="Describe your request..."
          />
          <div className="mt-2 flex flex-wrap gap-3">
            {EXAMPLE_PROMPTS.map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setRequest(p)}
                className="text-left text-xs text-gray-400 hover:text-brand hover:underline"
              >
                {p}
              </button>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card className="mb-6">
        <CardContent>
          <p className="mb-4 text-sm font-semibold text-gray-900">Detected fields</p>
          {!entities && <p className="mb-3 text-xs text-gray-400">Fields appear after parsing.</p>}
          <div className="grid grid-cols-2 gap-x-6 gap-y-4">
            <div>
              <Label>Topic</Label>
              <Input
                disabled={!entities}
                value={entities?.topic ?? ""}
                onChange={(e) => patch({ topic: e.target.value })}
              />
            </div>
            <div>
              <Label>Location</Label>
              <Input
                disabled={!entities}
                value={entities?.location ?? ""}
                onChange={(e) => patch({ location: e.target.value })}
              />
            </div>
            <div>
              <Label>Request type</Label>
              <Select
                disabled={!entities}
                value={entities?.requestType ?? ""}
                onChange={(e) =>
                  patch({ requestType: e.target.value as EntityFields["requestType"] })
                }
              >
                {!entities && <option value="" />}
                {REQUEST_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Time scope</Label>
              <Select
                disabled={!entities}
                value={entities?.timeScope ?? ""}
                onChange={(e) => patch({ timeScope: e.target.value })}
              >
                {!entities && <option value="" />}
                {TIME_SCOPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Audience</Label>
              <Select
                disabled={!entities}
                value={entities?.audience ?? ""}
                onChange={(e) => patch({ audience: e.target.value })}
              >
                {!entities && <option value="" />}
                {AUDIENCES.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </Select>
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="flex items-center gap-3">
        <Button
          onClick={entities ? retrieveData : submitRequest}
          disabled={loading || !request.trim()}
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" />}
          {entities ? "Retrieve data" : "Detect fields"}
        </Button>
        <Button variant="outline" onClick={saveDraft}>
          Save draft
        </Button>
      </div>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
    </div>
  );
}
