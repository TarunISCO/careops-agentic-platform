"use client";

import { ArchiveIcon, PlugZapIcon } from "lucide-react";
import { useTransition } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { archiveConfigAction, testConfigAction } from "@/lib/actions/models";

export function ConfigActions({ id, name, canArchive }: { id: string; name: string; canArchive: boolean }) {
  const [testing, startTest] = useTransition();
  const [archiving, startArchive] = useTransition();

  return (
    <div className="flex gap-2">
      <Button
        variant="outline"
        size="sm"
        disabled={testing}
        onClick={() =>
          startTest(async () => {
            const r = await testConfigAction(id);
            if (r.ok) toast.success(`${name} responded`, { description: `${r.model ?? ""} · ${r.latency_ms ?? "?"} ms` });
            else toast.error(`${name} failed`, { description: r.error ?? "Unknown error" });
          })
        }
      >
        {testing ? <Spinner /> : <PlugZapIcon />}
        Test
      </Button>
      {canArchive ? (
        <Dialog>
          <DialogTrigger asChild>
            <Button variant="ghost" size="sm" disabled={archiving}>
              {archiving ? <Spinner /> : <ArchiveIcon />}
              Archive
            </Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Archive {name}?</DialogTitle>
              <DialogDescription>
                It disappears from model pickers and its stored API key is destroyed. Past runs keep their link for audit.
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline">Cancel</Button>
              </DialogClose>
              <DialogClose asChild>
                <Button
                  variant="destructive"
                  onClick={() =>
                    startArchive(async () => {
                      const r = await archiveConfigAction(id);
                      if (r?.ok) toast.success(r.message);
                      else toast.error(r?.error ?? "Could not archive");
                    })
                  }
                >
                  Archive
                </Button>
              </DialogClose>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}
