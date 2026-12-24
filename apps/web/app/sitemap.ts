import type { MetadataRoute } from "next";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: new URL("/", process.env.TRACKER_SITE_URL || "https://games.zhixia.uk").href },
  ];
}
