import { expect, test } from "@playwright/test";

test("structured resume editor supports section navigation and work experience CRUD", async ({ page }) => {
  const stamp = Date.now();
  const email = `editor${stamp}@example.com`;

  await page.goto("/");
  const register = page.locator("form").nth(1);
  await register.getByLabel("Email").fill(email);
  await register.getByLabel("Password").fill("password123");
  await register.getByLabel("Display name").fill("Resume Editor Tester");
  await register.getByRole("button", { name: "Create account" }).click();

  await page.getByRole("link", { name: /Resumes/ }).click();
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Name").fill("Structured Resume");
  await expect(page.getByLabel("Name")).toHaveValue("Structured Resume");
  await page.getByRole("button", { name: "Create and edit" }).click();

  await expect(page.getByRole("heading", { name: "Resume Editor" })).toBeVisible();
  await page.getByLabel("Full name").fill("Editor Test User");
  await page.getByLabel("Professional title").fill("Platform Engineer");
  await page.getByLabel("Email").fill("editor.test@example.com");
  await page.getByLabel("Location").fill("Auckland, New Zealand");

  await page.getByRole("link", { name: "Professional Summary" }).click();
  await expect(page.getByRole("heading", { name: "Professional Summary" })).toBeVisible();
  await page.getByLabel("Professional summary").fill("Builds reliable platforms and practical developer tooling.");

  await page.getByRole("link", { name: "Work Experience" }).click();
  await page.getByRole("button", { name: "Add work experience" }).click();
  await page.getByRole("button", { name: "Add work experience" }).click();
  const workItems = page.locator(".resume-editor-content .section-panel");
  await expect(workItems).toHaveCount(2);
  await workItems.nth(0).getByLabel("Job title").fill("Platform Engineer");
  await workItems.nth(0).getByLabel("Job title").fill("Senior Platform Engineer");
  await workItems.nth(0).getByLabel("Company").fill("Example Systems");
  await workItems.nth(0).getByLabel("Description").fill("Designed and maintained internal platform services.");
  await workItems.nth(0).getByLabel("Achievements, one per line").fill("Reduced deployment time by 40%\nImproved service reliability");
  await workItems.nth(0).getByLabel("Technology stack, comma separated").fill("Python, PostgreSQL, Docker");
  await workItems.nth(1).getByLabel("Job title").fill("Temporary role to remove");
  await page.getByRole("button", { name: "Remove work experience 2" }).click();
  await expect(workItems).toHaveCount(1);

  await page.getByRole("link", { name: "Skills" }).click();
  await page.getByRole("button", { name: "Add skill group" }).click();
  await page.getByLabel("Group name").fill("Backend");
  await page.getByLabel("Skills, comma separated").fill("Python, PostgreSQL, Docker");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Resume changes saved.")).toBeVisible();

  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByRole("heading", { name: "Resume Preview" })).toBeVisible();
  const preview = page.frameLocator("iframe[title='Rendered resume preview']");
  await expect(preview.getByText("Editor Test User")).toBeVisible();
  await expect(preview.getByText("Senior Platform Engineer")).toBeVisible();
  await expect(preview.getByText("Example Systems")).toBeVisible();
  await expect(preview.locator(".skills-line")).toContainText("Python, PostgreSQL, Docker");

  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByRole("link", { name: "Work Experience" }).click();
  await expect(page.getByLabel("Job title")).toHaveValue("Senior Platform Engineer");
  await expect(page.getByRole("button", { name: "Remove work experience 2" })).toHaveCount(0);
});

test("job URL analysis fills the review form before import", async ({ page }) => {
  const stamp = Date.now();
  await page.route("**/api/job-search/analyze-url", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source: "SEEK",
        sourceUrl: "https://www.seek.co.nz/job/123456",
        applyUrl: "https://www.seek.co.nz/job/123456/apply",
        title: "Senior Platform Engineer",
        company: "Example Systems",
        location: "Auckland, New Zealand",
        workMode: "Hybrid",
        salaryText: "$130,000 - $150,000",
        originalDescription: "Build reliable platform services using Python and PostgreSQL.",
        analysis: { parserMode: "ai", rawChars: 42000, cleanedChars: 6200, contextChars: 6200, discardedPercent: 85, hasJobPostingJsonLd: true, warning: "" }
      })
    });
  });

  await page.goto("/");
  const register = page.locator("form").nth(1);
  await register.getByLabel("Email").fill(`urlimport${stamp}@example.com`);
  await register.getByLabel("Password").fill("password123");
  await register.getByLabel("Display name").fill("URL Import Tester");
  await register.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("link", { name: /Job Search/ }).click();

  await page.getByLabel("Job URL").fill("https://www.seek.co.nz/job/123456");
  await page.getByRole("button", { name: "Analyze URL" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByText("85% noise removed")).toBeVisible();
  await expect(page.getByLabel("Title")).toHaveValue("Senior Platform Engineer");
  await expect(page.getByLabel("Company")).toHaveValue("Example Systems");
  await expect(page.getByLabel("Work mode")).toHaveValue("Hybrid");
  await expect(page.getByLabel("Salary")).toHaveValue("$130,000 - $150,000");
  await expect(page.getByLabel("JD / Description")).toHaveValue(/Python and PostgreSQL/);
  await page.getByRole("button", { name: "Import Job" }).click();
  await expect(page.getByRole("heading", { name: "Senior Platform Engineer" })).toBeVisible();
  await expect(page.getByLabel("Company")).toHaveValue("Example Systems");
});

test("phase-one user can complete the core dashboard workflow", async ({ page }) => {
  const stamp = Date.now();
  const email = `ui${stamp}@example.com`;
  const company = `UiAcme${stamp}`;

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Career-Ops Personal Dashboard" })).toBeVisible();

  const register = page.locator("form").nth(1);
  await register.getByLabel("Email").fill(email);
  await register.getByLabel("Password").fill("password123");
  await register.getByLabel("Display name").fill("UI Tester");
  await register.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByRole("heading", { name: "Profile" })).toBeVisible();
  await page.getByLabel("Current title").fill("Frontend Developer");
  await page.getByLabel("Target locations").fill("Auckland, Remote");
  await page.getByLabel("Target titles").fill("Frontend Developer, Full Stack Developer");
  await page.getByLabel("Core skills").fill("React, TypeScript, Python");
  await page.getByLabel("Career story").fill("Builds useful user-facing tools.");
  await page.getByLabel("Job search goal").fill("Find a frontend role.");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();

  await page.getByRole("link", { name: /Resumes/ }).click();
  await expect(page.getByRole("heading", { name: "Resume Manager" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Name").fill("General Resume");
  await page.getByRole("button", { name: "Create and edit" }).click();
  await page.getByLabel("Full name").fill("UI Tester");
  await page.getByLabel("Professional title").fill("Frontend Developer");
  await page.getByLabel("Default resume").check();
  await page.getByRole("link", { name: "Professional Summary" }).click();
  await page.getByLabel("Professional summary").fill("Frontend developer focused on accessible product dashboards for New Zealand teams.");
  await page.getByRole("link", { name: "Skills" }).click();
  await page.getByRole("button", { name: "Add skill group" }).click();
  await page.getByLabel("Group name").fill("Technical Skills");
  await page.getByLabel("Skills, comma separated").fill("React, TypeScript, Python");
  await page.getByRole("link", { name: "Work Experience" }).click();
  await page.getByRole("button", { name: "Add work experience" }).click();
  await page.getByLabel("Job title").fill("Frontend Developer");
  await page.getByLabel("Company").fill("UI Product Team");
  await page.getByLabel("Achievements, one per line").fill("Built customer-facing dashboards with React and TypeScript.\nImproved usability and accessibility.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Resume changes saved.")).toBeVisible();
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByRole("heading", { name: "Resume Preview" })).toBeVisible();
  await expect(page.frameLocator("iframe[title='Rendered resume preview']").getByText("Professional Summary")).toBeVisible();
  await expect(page.frameLocator("iframe[title='Rendered resume preview']").getByText("React, TypeScript, Python")).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: /Export PDF/ }).first().click();
  await expect(page.getByText("PDF generated.")).toBeVisible();

  await page.getByRole("link", { name: /Resume Import/ }).click();
  await expect(page.getByRole("heading", { name: "Resume Import" })).toBeVisible();
  await page.setInputFiles("#resume-import-file", {
    name: "ui-imported-resume.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(
      [
        "# Professional Summary",
        "Imported UI resume focused on React dashboards.",
        "",
        "# Technical Skills",
        "- React, TypeScript, Python, PostgreSQL",
        "",
        "# Work Experience",
        "- Built imported workflows for resume parsing.",
        "- Improved candidate document preparation.",
        "",
        "# Projects",
        "- Resume Import flow.",
        "",
        "# Education",
        "- Bachelor of Computing",
        "",
        "# Certifications",
        "- Azure Fundamentals"
      ].join("\n")
    )
  });
  await expect(page.getByText("Parsed ui-imported-resume.md")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Existing resume data found.")).toBeVisible();
  await page.getByRole("button", { name: "Replace existing resume data" }).click();
  await page.getByRole("button", { name: "Confirm Import" }).click();
  await expect(page.getByRole("heading", { name: "Resume Preview" })).toBeVisible();
  await expect(page.frameLocator("iframe[title='Rendered resume preview']").getByText("Imported UI resume focused")).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("link", { name: /Resume Wizard/ }).click();
  await expect(page.getByRole("heading", { name: "Resume Wizard" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Skills" })).toBeVisible();

  await page.getByRole("link", { name: /Cover Letters/ }).click();
  await expect(page.getByRole("heading", { name: "Cover Letter Manager" })).toBeVisible();
  await page.getByLabel("Name").fill("Default Cover");
  await page.getByLabel("Markdown").fill("Dear Hiring Team,\n\nI am interested in the {{title}} role at {{company}}.");
  await page.getByLabel("Default template").check();
  await page.getByRole("button", { name: "Save template" }).click();
  await expect(page.getByText("Template saved.")).toBeVisible();

  await page.getByRole("link", { name: /Job Search/ }).click();
  await expect(page.getByRole("heading", { name: "Job Search" })).toBeVisible();
  const importForm = page.locator("form").nth(2);
  await page.getByLabel("Job URL").fill(`https://example.com/jobs/ui-${stamp}`);
  await importForm.getByLabel("Apply URL").fill(`https://example.com/apply/ui-${stamp}`);
  await importForm.getByLabel("Title").fill("Frontend Developer");
  await importForm.getByLabel("Company").fill(company);
  await importForm.getByLabel("Location").fill("Auckland");
  await importForm
    .getByLabel("JD / Description")
    .fill("We need React and TypeScript experience. Python is a bonus.");
  await importForm.getByRole("button", { name: "Import Job" }).click();

  await expect(page.getByRole("heading", { name: "Frontend Developer" })).toBeVisible();
  await page.getByRole("button", { name: /Evaluate Local/ }).click();
  await expect(page.getByText("Local evaluation complete.")).toBeVisible();
  await expect(page.getByText("Match score")).toBeVisible();

  await page.getByRole("button", { name: /Generate Prompt/ }).click();
  await expect(page.getByText(/Prompt generated/)).toBeVisible();
  await expect(page.getByText("Manual Prompt")).toBeVisible();

  await page.getByRole("button", { name: "Generate Cover" }).click();
  await expect(page.getByText("Cover letter draft generated.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Cover letter draft" })).toBeVisible();

  await page.getByRole("link", { name: /Jobs/ }).click();
  await expect(page.getByRole("heading", { name: "Jobs" })).toBeVisible();
  await expect(page.getByText(company)).toBeVisible();
  const jobRow = page.getByRole("row").filter({ hasText: company });
  await jobRow.getByRole("button", { name: "Mass", exact: true }).click();
  await expect(jobRow.getByText("MassApply")).toBeVisible();

  await page.getByRole("link", { name: /Batch Apply/ }).click();
  await expect(page.getByRole("heading", { name: "Batch Apply" })).toBeVisible();
  await expect(page.getByText(company)).toBeVisible();
  await page.getByRole("button", { name: "Select All" }).click();
  await expect(page.getByText("1 selected")).toBeVisible();
  await page.getByRole("button", { name: "Batch Generate Cover Letters" }).click();
  await expect(page.getByText(/Cover letters generated/)).toBeVisible();

  await page.getByRole("link", { name: /Dashboard/ }).click();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await expect(page.getByText("Total jobs")).toBeVisible();
  await expect(page.getByText("Ready to apply")).toBeVisible();
});
