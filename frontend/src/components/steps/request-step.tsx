"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { EXAMPLE_PROMPTS } from "@/lib/mock-api";
import { useWizardStore } from "@/store/wizard-store";
import { Sparkles } from "lucide-react";

export function RequestStep() {
  const { request, setRequest, submitRequest, loading } = useWizardStore();

  return (
    <StepShell
      stepId="request"
      continueLabel="Parse request"
      continueDisabled={!request.trim()}
      onContinue={submitRequest}
    >
      <Card>
        <CardContent className="space-y-4 pt-5">
          <div>
            <label
              htmlFor="request"
              className="mb-2 block text-sm font-medium text-slate-700"
            >
              What do you need to communicate?
            </label>
            <Textarea
              id="request"
              value={request}
              onChange={(e) => setRequest(e.target.value)}
              placeholder="e.g. Compare recent rainfall for Mobile and Baldwin Counties, Alabama."
              className="min-h-[160px] text-base"
              disabled={loading}
            />
            <p className="mt-2 text-xs text-slate-500">
              Only a plain-language request is required. ClearVis will extract
              topic, location, time, and request type for you to confirm.
            </p>
          </div>

          <div>
            <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-400">
              <Sparkles className="h-3.5 w-3.5" />
              Try an example
            </p>
            <div className="flex flex-col gap-2">
              {EXAMPLE_PROMPTS.map((prompt) => (
                <Button
                  key={prompt}
                  type="button"
                  variant="outline"
                  className="h-auto justify-start whitespace-normal px-3 py-2.5 text-left text-sm font-normal text-slate-700"
                  onClick={() => setRequest(prompt)}
                  disabled={loading}
                >
                  {prompt}
                </Button>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>
    </StepShell>
  );
}
