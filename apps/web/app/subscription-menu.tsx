"use client";

import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import type { Filters } from "./calendar-filters";
import { CalendarPlus } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

export default function SubscriptionMenu({ filters }: { filters: Filters }) {
  const [subscribePreviews, setSubscribePreviews] = useState(false);
  const subscriptionParams = new URLSearchParams();
  for (const game of filters.games) subscriptionParams.append("game", game);
  if (!filters.games.length) {
    for (const game of filters.hiddenGames) subscriptionParams.append("exclude_game", game);
  }
  for (const kind of filters.kinds) subscriptionParams.append("kind", kind);
  if (subscribePreviews) subscriptionParams.set("include_previews", "true");
  const subscriptionPath = "/backend/calendar.ics" + (subscriptionParams.size ? "?" + subscriptionParams : "");
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button className="order-last ml-auto" variant="outline" size="sm" type="button">
          <CalendarPlus aria-hidden="true" /> 订阅日历
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={8} collisionPadding={12} aria-label="订阅选项"
        className="max-w-[calc(100vw-1.5rem)] space-y-3 text-sm">
        <label><input type="checkbox" checked={subscribePreviews}
          onChange={event => setSubscribePreviews(event.target.checked)} /> 包含预告与预测</label>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" type="button" onClick={async () => {
            try {
              await navigator.clipboard.writeText(new URL(subscriptionPath, window.location.origin).href);
              toast.success("已复制订阅地址");
            } catch {
              toast.error("无法复制，可下载 ICS 文件");
            }
          }}>复制订阅地址</Button>
          <Button size="sm" variant="outline" asChild><a href={subscriptionPath} download>下载 ICS</a></Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
