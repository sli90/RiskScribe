"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useWizardStore } from "@/store/wizard-store";
import { FileText, Lock, Unlock } from "lucide-react";

export function StoryStep() {
  const { result, setStoryRoles, goNext } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="story" hideContinue>
        <p className="text-sm text-slate-500">No story roles yet.</p>
      </StepShell>
    );
  }

  return (
    <StepShell stepId="story" onContinue={goNext}>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-teal-700" />
            Fact-locked story blocks
          </CardTitle>
          <CardDescription>
            Evidence and source roles stay tied to retrieved records. You may
            refine presentation wording on unlocked fields.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {result.storyRoles.map((role, index) => (
            <div
              key={role.id}
              className="rounded-xl border border-slate-100 bg-slate-50/50 p-4"
            >
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <Label className="mb-0">{role.label}</Label>
                {role.factLocked ? (
                  <Badge tone="info" className="gap-1">
                    <Lock className="h-3 w-3" />
                    fact-locked
                  </Badge>
                ) : (
                  <Badge tone="neutral" className="gap-1">
                    <Unlock className="h-3 w-3" />
                    editable
                  </Badge>
                )}
                {role.complete ? (
                  <Badge tone="success">complete</Badge>
                ) : (
                  <Badge tone="warning">incomplete</Badge>
                )}
              </div>
              <Textarea
                value={role.content}
                disabled={role.factLocked}
                onChange={(e) => {
                  const next = result.storyRoles.map((r, i) =>
                    i === index ? { ...r, content: e.target.value } : r,
                  );
                  setStoryRoles(next);
                }}
                className={role.factLocked ? "bg-sky-50/60" : "bg-white"}
              />
              {role.evidenceIds && role.evidenceIds.length > 0 && (
                <p className="mt-1.5 text-xs text-slate-400">
                  Evidence: {role.evidenceIds.join(", ")}
                </p>
              )}
            </div>
          ))}
        </CardContent>
      </Card>
    </StepShell>
  );
}
