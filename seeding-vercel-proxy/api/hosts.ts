import type { VercelRequest, VercelResponse } from "@vercel/node";

export default async function handler(_req: VercelRequest, res: VercelResponse) {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Cache-Control", "public, max-age=300");
  res.status(200).json({
    allowedHosts: [
      "rallynsw.com.au",
      "vicrally.com.au",
      "qldrallychampionship.com",
      "amsag.com.au"
    ],
    count: 4
  });
}
