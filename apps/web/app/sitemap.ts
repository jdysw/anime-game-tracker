import type { MetadataRoute } from "next";
import { games } from "./public-data";

export default function sitemap(): MetadataRoute.Sitemap {
  return ["", "/games", ...Object.keys(games).map(slug => "/games/" + slug)]
    .map(path => ({ url: new URL(path || "/", process.env.TRACKER_SITE_URL || "https://games.zhixia.uk").href }));
}
