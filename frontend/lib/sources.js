// Names shown for each source key the backend uses.
export const SOURCE_NAMES = {
  linkedin: "LinkedIn posts",
  manual: "Added by hand",
  greenhouse: "Greenhouse career pages",
  lever: "Lever career pages",
  ashby: "Ashby career pages",
  himalayas: "Himalayas",
  remoteok: "RemoteOK",
  remotive: "Remotive",
  jobicy: "Jobicy",
  weworkremotely: "We Work Remotely",
  job_alerts: "Job-alert emails",
  "alert:naukri": "Naukri alerts",
  "alert:linkedin": "LinkedIn Jobs alerts",
  "alert:instahyre": "Instahyre alerts",
  "alert:wellfound": "Wellfound alerts",
  "alert:cutshort": "Cutshort alerts",
  "alert:naukrigulf": "Naukrigulf alerts",
  "alert:bayt": "Bayt alerts",
  "alert:gulftalent": "GulfTalent alerts",
};

export const sourceName = (key) => SOURCE_NAMES[key] || key || "LinkedIn posts";

// The "From" filter on the Apply manually page (values: see the backend's ?source=).
export const SOURCE_GROUPS = [
  { value: "", label: "All sources" },
  { value: "greenhouse,lever,ashby", label: "Company career pages" },
  { value: "himalayas,remoteok,remotive,jobicy,weworkremotely", label: "Remote job boards" },
  { value: "alert:", label: "Job-alert emails" },
];
