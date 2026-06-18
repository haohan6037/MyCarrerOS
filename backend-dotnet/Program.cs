using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.EntityFrameworkCore;

var builder = WebApplication.CreateBuilder(args);
var root = Path.GetFullPath(Path.Combine(builder.Environment.ContentRootPath, ".."));
var postgresConnection = Environment.GetEnvironmentVariable("MYCAREEROSDB_CONNECTION")
    ?? builder.Configuration.GetConnectionString("MyCareerOSDB")
    ?? "Host=localhost;Port=5432;Database=MyCareerOSDB;Username=happyfamily;Search Path=career_dotnet,public";

builder.Services.AddDbContext<AppDb>(options =>
    options.UseNpgsql(postgresConnection));
builder.Services.AddCors(options =>
    options.AddDefaultPolicy(policy => policy.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod()));
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen();
builder.Services.AddSingleton(new AppPaths(root));
builder.Services.AddScoped<ICareerOpsService, CareerOpsService>();

var app = builder.Build();
app.UseCors();
app.UseSwagger();
app.UseSwaggerUI();

using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<AppDb>();
    db.Database.ExecuteSqlRaw("CREATE SCHEMA IF NOT EXISTS career_dotnet");
    db.Database.ExecuteSqlRaw("SET search_path TO career_dotnet, public");
    if (!DotnetSchemaExists(db))
    {
        db.Database.ExecuteSqlRaw(db.Database.GenerateCreateScript());
    }
    if (!db.Settings.Any())
    {
        db.Settings.Add(new Setting
        {
            Id = 1,
            CareerOpsRootPath = Path.Combine(root, "career-ops"),
            UpdatedAt = DateTimeOffset.UtcNow
        });
        db.SaveChanges();
    }
}

app.MapGet("/api/health", (AppDb db) => Results.Json(new
{
    ok = true,
    database = "PostgreSQL/MyCareerOSDB",
    provider = db.Database.ProviderName,
    connectionString = RedactConnectionString(db.Database.GetConnectionString()),
    settings = db.Settings.Single()
}));

app.MapPost("/api/auth/register", async (AppDb db, AuthRequest request) =>
{
    var email = (request.Email ?? "").Trim().ToLowerInvariant();
    if (email.Length == 0 || string.IsNullOrWhiteSpace(request.Password))
        return Results.BadRequest(new { error = "Email and password are required" });
    if (await db.Users.AnyAsync(user => user.Email == email))
        return Results.Conflict(new { error = "Email is already registered" });

    var now = DateTimeOffset.UtcNow;
    var user = new User
    {
        Id = Guid.NewGuid(),
        Email = email,
        PasswordHash = Passwords.Hash(request.Password),
        DisplayName = string.IsNullOrWhiteSpace(request.DisplayName) ? email.Split('@')[0] : request.DisplayName!,
        PreferredLanguage = request.PreferredLanguage ?? "zh-CN",
        CreatedAt = now,
        UpdatedAt = now
    };
    db.Users.Add(user);
    db.UserProfiles.Add(new UserProfile { Id = Guid.NewGuid(), UserId = user.Id, UpdatedAt = now });
    await db.SaveChangesAsync();
    return Results.Json(new { token = Tokens.Create(user.Id), user });
});

app.MapPost("/api/auth/login", async (AppDb db, AuthRequest request) =>
{
    var email = (request.Email ?? "").Trim().ToLowerInvariant();
    var user = await db.Users.FirstOrDefaultAsync(item => item.Email == email);
    if (user is null || !Passwords.Verify(request.Password ?? "", user.PasswordHash))
        return Results.Json(new { error = "Invalid email or password" }, statusCode: 401);
    return Results.Json(new { token = Tokens.Create(user.Id), user });
});

app.MapGet("/api/auth/me", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var user = await db.Users.FindAsync(userId.Value);
    var profile = await db.UserProfiles.FirstOrDefaultAsync(item => item.UserId == userId.Value);
    return Results.Json(new { user, profile });
});

app.MapGet("/api/settings", async (HttpContext http, AppDb db) =>
{
    if (RequireUser(http) is null) return Unauthorized();
    return Results.Json(await db.Settings.SingleAsync());
});

app.MapPut("/api/settings", async (HttpContext http, AppDb db, Setting input) =>
{
    if (RequireUser(http) is null) return Unauthorized();
    var settings = await db.Settings.SingleAsync();
    settings.CareerOpsRootPath = input.CareerOpsRootPath ?? settings.CareerOpsRootPath;
    settings.CliCommand = input.CliCommand ?? settings.CliCommand;
    settings.CliArguments = input.CliArguments ?? settings.CliArguments;
    settings.NodeCommand = input.NodeCommand ?? settings.NodeCommand;
    settings.NpmCommand = input.NpmCommand ?? settings.NpmCommand;
    settings.DefaultCvPath = input.DefaultCvPath ?? settings.DefaultCvPath;
    settings.ProfilePath = input.ProfilePath ?? settings.ProfilePath;
    settings.TrackerPath = input.TrackerPath ?? settings.TrackerPath;
    settings.ReportsPath = input.ReportsPath ?? settings.ReportsPath;
    settings.OutputPath = input.OutputPath ?? settings.OutputPath;
    settings.AiProvider = input.AiProvider ?? settings.AiProvider;
    settings.AiApiBase = input.AiApiBase ?? settings.AiApiBase;
    if (!string.IsNullOrWhiteSpace(input.AiApiKey)) settings.AiApiKey = input.AiApiKey;
    settings.AiModel = input.AiModel ?? settings.AiModel;
    settings.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(settings);
});

app.MapGet("/api/career-ops/health", async (HttpContext http, ICareerOpsService careerOps, bool runDoctor = false) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.CheckHealthAsync(userId.Value, runDoctor));
});

app.MapPost("/api/career-ops/sync-profile", async (HttpContext http, ICareerOpsService careerOps) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.SyncUserProfileToCareerOpsAsync(userId.Value);
    return result is null ? Results.NotFound(new { error = "Profile not found" }) : Results.Json(result);
});

app.MapPost("/api/career-ops/sync-resume/{id:guid}", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.SyncResumeToCareerOpsAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Resume not found" }) : Results.Json(result);
});

app.MapPost("/api/career-ops/sync-tracker", async (HttpContext http, ICareerOpsService careerOps) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.SyncTrackerToDatabaseAsync(userId.Value));
});

app.MapPost("/api/career-ops/sync-results", async (HttpContext http, ICareerOpsService careerOps) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.SyncResultsToDatabaseAsync(userId.Value, null));
});

app.MapGet("/api/career-ops/runs", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var runs = await db.CareerOpsRuns.Where(item => item.UserId == userId).ToListAsync();
    return Results.Json(runs.OrderByDescending(item => item.StartedAt).Take(100));
});

app.MapGet("/api/career-ops/runs/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var run = await db.CareerOpsRuns.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    return run is null ? Results.NotFound(new { error = "Run not found" }) : Results.Json(run);
});

app.MapPut("/api/profile", async (HttpContext http, AppDb db, ProfileRequest input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var user = await db.Users.FindAsync(userId.Value);
    var profile = await db.UserProfiles.FirstAsync(item => item.UserId == userId.Value);
    user!.DisplayName = input.DisplayName ?? user.DisplayName;
    user.PreferredLanguage = input.PreferredLanguage ?? user.PreferredLanguage;
    user.UpdatedAt = DateTimeOffset.UtcNow;
    profile.CurrentTitle = input.CurrentTitle ?? "";
    profile.TargetTitlesJson = JsonSerializer.Serialize(input.TargetTitles ?? []);
    profile.TargetLocationsJson = JsonSerializer.Serialize(input.TargetLocations ?? []);
    profile.CoreSkillsJson = JsonSerializer.Serialize(input.CoreSkills ?? []);
    profile.CareerStory = input.CareerStory ?? "";
    profile.Strengths = input.Strengths ?? "";
    profile.Weaknesses = input.Weaknesses ?? "";
    profile.AvoidRoles = input.AvoidRoles ?? "";
    profile.JobSearchGoal = input.JobSearchGoal ?? "";
    profile.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(new { user, profile });
});

app.MapGet("/api/resumes", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var resumes = await db.Resumes.Where(item => item.UserId == userId).ToListAsync();
    return Results.Json(resumes.OrderByDescending(item => item.UpdatedAt));
});

app.MapPost("/api/resumes", async (HttpContext http, AppDb db, Resume input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    if (input.IsDefault) await db.Resumes.Where(item => item.UserId == userId).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    var now = DateTimeOffset.UtcNow;
    input.Id = Guid.NewGuid();
    input.UserId = userId.Value;
    input.CreatedAt = now;
    input.UpdatedAt = now;
    db.Resumes.Add(input);
    await db.SaveChangesAsync();
    return Results.Json(input, statusCode: 201);
});

app.MapGet("/api/resumes/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var resume = await db.Resumes.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    return resume is null ? Results.NotFound(new { error = "Resume not found" }) : Results.Json(resume);
});

app.MapPut("/api/resumes/{id:guid}", async (HttpContext http, AppDb db, Guid id, Resume input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var resume = await db.Resumes.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (resume is null) return Results.NotFound(new { error = "Resume not found" });
    if (input.IsDefault) await db.Resumes.Where(item => item.UserId == userId && item.Id != id).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    resume.Name = input.Name ?? resume.Name;
    resume.Type = input.Type ?? resume.Type;
    resume.ContentMarkdown = input.ContentMarkdown ?? resume.ContentMarkdown;
    resume.IsDefault = input.IsDefault;
    resume.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(resume);
});

app.MapDelete("/api/resumes/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var resume = await db.Resumes.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (resume is null) return Results.NotFound(new { error = "Resume not found" });
    db.Resumes.Remove(resume);
    await db.SaveChangesAsync();
    return Results.Json(new { deleted = true });
});

app.MapPost("/api/resumes/{id:guid}/set-default", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var resume = await db.Resumes.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (resume is null) return Results.NotFound(new { error = "Resume not found" });
    await db.Resumes.Where(item => item.UserId == userId).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    resume.IsDefault = true;
    resume.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(resume);
});

app.MapPost("/api/resumes/{id:guid}/sync-to-career-ops", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.SyncResumeToCareerOpsAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Resume not found" }) : Results.Json(result);
});

app.MapGet("/api/cover-letter-templates", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var templates = await db.CoverLetterTemplates.Where(item => item.UserId == userId).ToListAsync();
    return Results.Json(templates.OrderByDescending(item => item.IsDefault).ThenByDescending(item => item.UpdatedAt));
});

app.MapPost("/api/cover-letter-templates", async (HttpContext http, AppDb db, CoverLetterTemplate input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    if (input.IsDefault) await db.CoverLetterTemplates.Where(item => item.UserId == userId).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    var now = DateTimeOffset.UtcNow;
    input.Id = Guid.NewGuid();
    input.UserId = userId.Value;
    input.CreatedAt = now;
    input.UpdatedAt = now;
    db.CoverLetterTemplates.Add(input);
    await db.SaveChangesAsync();
    return Results.Json(input, statusCode: 201);
});

app.MapPut("/api/cover-letter-templates/{id:guid}", async (HttpContext http, AppDb db, Guid id, CoverLetterTemplate input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var template = await db.CoverLetterTemplates.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (template is null) return Results.NotFound(new { error = "Template not found" });
    if (input.IsDefault) await db.CoverLetterTemplates.Where(item => item.UserId == userId && item.Id != id).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    template.Name = input.Name ?? template.Name;
    template.ContentMarkdown = input.ContentMarkdown ?? template.ContentMarkdown;
    template.IsDefault = input.IsDefault;
    template.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(template);
});

app.MapDelete("/api/cover-letter-templates/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var template = await db.CoverLetterTemplates.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (template is null) return Results.NotFound(new { error = "Template not found" });
    db.CoverLetterTemplates.Remove(template);
    await db.SaveChangesAsync();
    return Results.Json(new { deleted = true });
});

app.MapPost("/api/cover-letter-templates/{id:guid}/set-default", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var template = await db.CoverLetterTemplates.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (template is null) return Results.NotFound(new { error = "Template not found" });
    await db.CoverLetterTemplates.Where(item => item.UserId == userId).ExecuteUpdateAsync(setters => setters.SetProperty(item => item.IsDefault, false));
    template.IsDefault = true;
    template.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(template);
});

app.MapPost("/api/job-search/generate-url", (HttpContext http, SearchRequest input) =>
{
    if (RequireUser(http) is null) return Unauthorized();
    var keywords = Uri.EscapeDataString(input.Keywords ?? "");
    var location = Uri.EscapeDataString(input.Location ?? "");
    var url = string.Equals(input.Source, "LinkedIn", StringComparison.OrdinalIgnoreCase)
        ? $"https://www.linkedin.com/jobs/search/?keywords={keywords}&location={location}"
        : $"https://www.seek.co.nz/{keywords}-jobs?where={location}";
    return Results.Json(new { url });
});

app.MapPost("/api/job-search/import-text", async (HttpContext http, AppDb db, Job input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var now = DateTimeOffset.UtcNow;
    input.Id = Guid.NewGuid();
    input.UserId = userId.Value;
    input.Status = "Imported";
    input.FoundAt = now;
    input.CreatedAt = now;
    input.UpdatedAt = now;
    db.Jobs.Add(input);
    await db.SaveChangesAsync();
    return Results.Json(input, statusCode: 201);
});

app.MapPost("/api/job-search/import-single", async (HttpContext http, AppDb db, Job input) =>
{
    return await ImportJob(http, db, input);
});

app.MapPost("/api/job-search/import-from-career-ops-tracker", async (HttpContext http, ICareerOpsService careerOps) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.SyncTrackerToDatabaseAsync(userId.Value));
});

app.MapPost("/api/jobs", async (HttpContext http, AppDb db, Job input) =>
{
    return await ImportJob(http, db, input);
});

app.MapGet("/api/jobs", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var jobs = await db.Jobs.Where(item => item.UserId == userId).ToListAsync();
    return Results.Json(jobs.OrderByDescending(item => item.MatchScore).ThenByDescending(item => item.UpdatedAt));
});

app.MapGet("/api/jobs/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    var reports = await db.CareerOpsReports.Where(item => item.JobId == id && item.UserId == userId).ToListAsync();
    var report = reports.OrderByDescending(item => item.UpdatedAt).FirstOrDefault();
    return Results.Json(new { job.Id, job.UserId, job.Source, job.SourceUrl, job.ApplyUrl, job.Title, job.Company, job.Location, job.WorkMode, job.SalaryText, job.OriginalDescription, job.TranslatedDescription, job.TranslationLanguage, job.MatchScore, job.MatchGrade, job.MatchSummary, job.StrengthsJson, job.GapsJson, job.Recommendation, job.Tag, job.Status, job.CareerOpsReportPath, job.CareerOpsOutputPath, job.CareerOpsTrackerId, job.FoundAt, job.EvaluatedAt, job.AppliedAt, job.CreatedAt, job.UpdatedAt, latest_career_ops_report = report });
});

app.MapPut("/api/jobs/{id:guid}", async (HttpContext http, AppDb db, Guid id, Job input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    job.Source = MergeText(job.Source, input.Source);
    job.SourceUrl = MergeText(job.SourceUrl, input.SourceUrl);
    job.ApplyUrl = MergeText(job.ApplyUrl, input.ApplyUrl);
    job.Title = MergeText(job.Title, input.Title);
    job.Company = MergeText(job.Company, input.Company);
    job.Location = MergeText(job.Location, input.Location);
    job.WorkMode = MergeText(job.WorkMode, input.WorkMode);
    job.SalaryText = MergeText(job.SalaryText, input.SalaryText);
    job.OriginalDescription = MergeText(job.OriginalDescription, input.OriginalDescription);
    job.TranslatedDescription = MergeText(job.TranslatedDescription, input.TranslatedDescription);
    job.TranslationLanguage = MergeText(job.TranslationLanguage, input.TranslationLanguage);
    job.Tag = string.IsNullOrWhiteSpace(input.Tag) ? job.Tag : input.Tag;
    job.Status = string.IsNullOrWhiteSpace(input.Status) ? job.Status : input.Status;
    job.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(job);
});

app.MapDelete("/api/jobs/{id:guid}", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    db.Jobs.Remove(job);
    await db.SaveChangesAsync();
    return Results.Json(new { deleted = true });
});

app.MapPost("/api/jobs/{id:guid}/evaluate-local", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    var profile = await db.UserProfiles.FirstAsync(item => item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    var text = $"{job.Title} {job.Company} {job.OriginalDescription}".ToLowerInvariant();
    var skills = JsonSerializer.Deserialize<List<string>>(profile.CoreSkillsJson) ?? [];
    var titles = JsonSerializer.Deserialize<List<string>>(profile.TargetTitlesJson) ?? [];
    var matchedSkills = skills.Where(skill => text.Contains(skill.ToLowerInvariant())).ToList();
    var matchedTitles = titles.Where(title => text.Contains(title.ToLowerInvariant())).ToList();
    var score = Math.Min(98, 35 + matchedSkills.Count * 8 + matchedTitles.Count * 12 + (job.OriginalDescription.Length > 800 ? 8 : 0));
    var grade = score >= 85 ? "A" : score >= 72 ? "B" : score >= 58 ? "C" : score >= 40 ? "D" : "F";
    var recommendation = score >= 78 ? "Priority" : score >= 55 ? "MassApply" : "Skip";
    job.MatchScore = score;
    job.MatchGrade = grade;
    job.MatchSummary = $"Local fallback score {score}/100 ({grade}). Recommendation: {recommendation}.";
    job.StrengthsJson = JsonSerializer.Serialize(matchedSkills.Select(skill => $"Matched skill: {skill}").ToList());
    job.GapsJson = JsonSerializer.Serialize(matchedSkills.Count == 0 ? ["JD does not clearly mention your configured core skills."] : Array.Empty<string>());
    job.Recommendation = recommendation;
    job.Tag = recommendation;
    job.Status = "Evaluated";
    job.EvaluatedAt = DateTimeOffset.UtcNow;
    job.UpdatedAt = DateTimeOffset.UtcNow;
    await AddRun(db, userId.Value, "EvaluateLocal", "Succeeded", id, stdout: job.MatchSummary);
    await db.SaveChangesAsync();
    return Results.Json(job);
});

app.MapPost("/api/jobs/{id:guid}/evaluate-career-ops", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.EvaluateJobWithCareerOpsAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/{id:guid}/translate", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.TranslateJobDescriptionAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/{id:guid}/mark", async (HttpContext http, AppDb db, Guid id, MarkRequest input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    job.Tag = string.IsNullOrWhiteSpace(input.Tag) ? "Unmarked" : input.Tag!;
    job.Recommendation = job.Tag == "Unmarked" ? job.Recommendation : job.Tag;
    job.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(job);
});

app.MapPost("/api/jobs/{id:guid}/status", async (HttpContext http, AppDb db, Guid id, StatusRequest input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (job is null) return Results.NotFound(new { error = "Job not found" });
    job.Status = string.IsNullOrWhiteSpace(input.Status) ? job.Status : input.Status!;
    if (job.Status == "Applied") job.AppliedAt = DateTimeOffset.UtcNow;
    job.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(job);
});

app.MapPost("/api/jobs/{id:guid}/generate-career-ops-prompt", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.GenerateCareerOpsPromptAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/{id:guid}/run-career-ops-cli", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.RunCareerOpsCliAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/{id:guid}/generate-cover-career-ops", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.GenerateCoverLetterAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/{id:guid}/generate-tailored-cv-career-ops", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var result = await careerOps.GenerateTailoredCvAsync(userId.Value, id);
    return result is null ? Results.NotFound(new { error = "Job not found" }) : Results.Json(result);
});

app.MapPost("/api/jobs/batch-evaluate-career-ops", async (HttpContext http, ICareerOpsService careerOps, BatchRequest? input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.BatchEvaluateAsync(userId.Value, input?.JobIds));
});

app.MapPost("/api/jobs/batch-generate-cover-career-ops", async (HttpContext http, ICareerOpsService careerOps, BatchRequest? input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.BatchGenerateCoverLettersAsync(userId.Value, input?.JobIds));
});

app.MapGet("/api/jobs/{id:guid}/materials", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var materials = await db.Materials.Where(item => item.JobId == id && item.UserId == userId).ToListAsync();
    return Results.Json(materials.OrderByDescending(item => item.UpdatedAt));
});

app.MapPut("/api/materials/{id:guid}", async (HttpContext http, AppDb db, Guid id, Material input) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var material = await db.Materials.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (material is null) return Results.NotFound(new { error = "Material not found" });
    material.ResumeDraftMarkdown = input.ResumeDraftMarkdown ?? material.ResumeDraftMarkdown;
    material.CoverLetterDraftMarkdown = input.CoverLetterDraftMarkdown ?? material.CoverLetterDraftMarkdown;
    material.CareerOpsCvPdfPath = input.CareerOpsCvPdfPath ?? material.CareerOpsCvPdfPath;
    material.CareerOpsCoverLetterPdfPath = input.CareerOpsCoverLetterPdfPath ?? material.CareerOpsCoverLetterPdfPath;
    material.AiNotes = input.AiNotes ?? material.AiNotes;
    material.Status = string.IsNullOrWhiteSpace(input.Status) ? material.Status : input.Status;
    material.UpdatedAt = DateTimeOffset.UtcNow;
    await db.SaveChangesAsync();
    return Results.Json(material);
});

app.MapPost("/api/materials/{id:guid}/approve", async (HttpContext http, AppDb db, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var material = await db.Materials.FirstOrDefaultAsync(item => item.Id == id && item.UserId == userId);
    if (material is null) return Results.NotFound(new { error = "Material not found" });
    material.Status = "Approved";
    material.UpdatedAt = DateTimeOffset.UtcNow;
    var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == material.JobId && item.UserId == userId);
    if (job is not null && job.Status != "Applied")
    {
        job.Status = "ReadyToApply";
        job.UpdatedAt = DateTimeOffset.UtcNow;
    }
    await db.SaveChangesAsync();
    return Results.Json(material);
});

app.MapPost("/api/jobs/{id:guid}/sync-career-ops-result", async (HttpContext http, ICareerOpsService careerOps, Guid id) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    return Results.Json(await careerOps.SyncResultsToDatabaseAsync(userId.Value, id));
});

app.MapGet("/api/dashboard/summary", async (HttpContext http, AppDb db) =>
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var jobs = await db.Jobs.Where(item => item.UserId == userId).ToListAsync();
    return Results.Json(new
    {
        counts = new
        {
            totalJobs = jobs.Count,
            evaluatedJobs = jobs.Count(job => new[] { "Evaluated", "ReadyToApply", "Applied", "Interviewing", "Rejected", "Offer" }.Contains(job.Status)),
            highScoreJobs = jobs.Count(job => job.MatchScore >= 75),
            massApplyJobs = jobs.Count(job => job.Tag == "MassApply"),
            priorityJobs = jobs.Count(job => job.Tag == "Priority"),
            readyToApply = jobs.Count(job => job.Status == "ReadyToApply"),
            appliedJobs = jobs.Count(job => job.Status == "Applied")
        },
        topJobs = jobs.OrderByDescending(job => job.MatchScore).Take(5),
        weeklyAdvice = "Focus on Priority jobs first, then batch prepare MassApply cover letters.",
        bestFitSummary = "Best-fit roles are inferred from match score and your configured target skills.",
        nextActions = new[] { "Review ready-to-apply jobs and manually submit the strongest applications." }
    });
});

app.Run();

static IResult Unauthorized() => Results.Json(new { error = "Authentication required" }, statusCode: 401);

static string MergeText(string current, string? incoming)
{
    return string.IsNullOrWhiteSpace(incoming) ? current : incoming;
}

static string RedactConnectionString(string? connectionString)
{
    if (string.IsNullOrWhiteSpace(connectionString)) return "";
    return System.Text.RegularExpressions.Regex.Replace(
        connectionString,
        "(Password|Pwd)=[^;]*",
        "$1=<redacted>",
        System.Text.RegularExpressions.RegexOptions.IgnoreCase
    );
}

static bool DotnetSchemaExists(AppDb db)
{
    var connection = db.Database.GetDbConnection();
    if (connection.State != System.Data.ConnectionState.Open)
    {
        connection.Open();
    }
    using var command = connection.CreateCommand();
    command.CommandText = "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'career_dotnet' AND table_name = 'Settings')";
    return command.ExecuteScalar() is bool exists && exists;
}

static Guid? RequireUser(HttpContext http)
{
    var auth = http.Request.Headers.Authorization.ToString();
    if (!auth.StartsWith("Bearer ", StringComparison.OrdinalIgnoreCase)) return null;
    return Tokens.Parse(auth["Bearer ".Length..].Trim());
}

static async Task<IResult> ImportJob(HttpContext http, AppDb db, Job input)
{
    var userId = RequireUser(http);
    if (userId is null) return Unauthorized();
    var now = DateTimeOffset.UtcNow;
    input.Id = Guid.NewGuid();
    input.UserId = userId.Value;
    input.Source = string.IsNullOrWhiteSpace(input.Source) ? "Manual" : input.Source;
    input.Status = string.IsNullOrWhiteSpace(input.Status) ? "Imported" : input.Status;
    input.Tag = string.IsNullOrWhiteSpace(input.Tag) ? "Unmarked" : input.Tag;
    input.FoundAt = input.FoundAt ?? now;
    input.CreatedAt = now;
    input.UpdatedAt = now;
    db.Jobs.Add(input);
    await db.SaveChangesAsync();
    return Results.Json(input, statusCode: 201);
}

static async Task AddRun(AppDb db, Guid userId, string type, string status, Guid? jobId = null, string stdout = "", string stderr = "", string errorMessage = "")
{
    db.CareerOpsRuns.Add(new CareerOpsRun
    {
        Id = Guid.NewGuid(),
        UserId = userId,
        JobId = jobId,
        RunType = type,
        Status = status,
        StdOut = stdout,
        StdErr = stderr,
        ErrorMessage = errorMessage,
        StartedAt = DateTimeOffset.UtcNow,
        CompletedAt = DateTimeOffset.UtcNow
    });
    await Task.CompletedTask;
}

record AppPaths(string Root);
record AuthRequest(string? Email, string? Password, string? DisplayName, string? PreferredLanguage);
record ProfileRequest(string? DisplayName, string? PreferredLanguage, string? CurrentTitle, List<string>? TargetTitles, List<string>? TargetLocations, List<string>? CoreSkills, string? CareerStory, string? Strengths, string? Weaknesses, string? AvoidRoles, string? JobSearchGoal);
record SearchRequest(string? Source, string? Keywords, string? Location);
record MarkRequest(string? Tag);
record StatusRequest(string? Status);
record BatchRequest(List<Guid>? JobIds);
record PromptResult(string prompt, string promptPath);
record ProcessRunResult(int ExitCode, string StdOut, string StdErr);

class AppDb(DbContextOptions<AppDb> options) : DbContext(options)
{
    public DbSet<User> Users => Set<User>();
    public DbSet<UserProfile> UserProfiles => Set<UserProfile>();
    public DbSet<Setting> Settings => Set<Setting>();
    public DbSet<Resume> Resumes => Set<Resume>();
    public DbSet<CoverLetterTemplate> CoverLetterTemplates => Set<CoverLetterTemplate>();
    public DbSet<Job> Jobs => Set<Job>();
    public DbSet<Material> Materials => Set<Material>();
    public DbSet<CareerOpsRun> CareerOpsRuns => Set<CareerOpsRun>();
    public DbSet<CareerOpsReport> CareerOpsReports => Set<CareerOpsReport>();
}

class User { public Guid Id { get; set; } public string Email { get; set; } = ""; public string PasswordHash { get; set; } = ""; public string DisplayName { get; set; } = ""; public string PreferredLanguage { get; set; } = "zh-CN"; public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }
class UserProfile { public Guid Id { get; set; } public Guid UserId { get; set; } public string CurrentTitle { get; set; } = ""; public string TargetTitlesJson { get; set; } = "[]"; public string TargetLocationsJson { get; set; } = "[]"; public string CoreSkillsJson { get; set; } = "[]"; public string CareerStory { get; set; } = ""; public string Strengths { get; set; } = ""; public string Weaknesses { get; set; } = ""; public string AvoidRoles { get; set; } = ""; public string JobSearchGoal { get; set; } = ""; public DateTimeOffset UpdatedAt { get; set; } }
class Setting { public int Id { get; set; } public string CareerOpsRootPath { get; set; } = "../career-ops"; public string CliCommand { get; set; } = "claude"; public string CliArguments { get; set; } = ""; public string NodeCommand { get; set; } = "node"; public string NpmCommand { get; set; } = "npm"; public string DefaultCvPath { get; set; } = "cv.md"; public string ProfilePath { get; set; } = "config/profile.yml"; public string TrackerPath { get; set; } = "data/applications.md"; public string ReportsPath { get; set; } = "reports"; public string OutputPath { get; set; } = "output"; public string AiProvider { get; set; } = "LocalFallback"; public string AiApiBase { get; set; } = "https://api.openai.com/v1"; public string AiApiKey { get; set; } = ""; public string AiModel { get; set; } = "manual"; public DateTimeOffset UpdatedAt { get; set; } }
class Resume { public Guid Id { get; set; } public Guid UserId { get; set; } public string Name { get; set; } = ""; public string Type { get; set; } = "General"; public string ContentMarkdown { get; set; } = ""; public bool IsDefault { get; set; } public bool SyncedToCareerOps { get; set; } public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }
class CoverLetterTemplate { public Guid Id { get; set; } public Guid UserId { get; set; } public string Name { get; set; } = ""; public string ContentMarkdown { get; set; } = ""; public bool IsDefault { get; set; } public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }
class Job { public Guid Id { get; set; } public Guid UserId { get; set; } public string Source { get; set; } = "Manual"; public string SourceUrl { get; set; } = ""; public string ApplyUrl { get; set; } = ""; public string Title { get; set; } = ""; public string Company { get; set; } = ""; public string Location { get; set; } = ""; public string WorkMode { get; set; } = ""; public string SalaryText { get; set; } = ""; public string OriginalDescription { get; set; } = ""; public string TranslatedDescription { get; set; } = ""; public string TranslationLanguage { get; set; } = ""; public int MatchScore { get; set; } public string MatchGrade { get; set; } = ""; public string MatchSummary { get; set; } = ""; public string StrengthsJson { get; set; } = "[]"; public string GapsJson { get; set; } = "[]"; public string Recommendation { get; set; } = ""; public string Tag { get; set; } = "Unmarked"; public string Status { get; set; } = "Imported"; public string CareerOpsReportPath { get; set; } = ""; public string CareerOpsOutputPath { get; set; } = ""; public string CareerOpsTrackerId { get; set; } = ""; public DateTimeOffset? FoundAt { get; set; } public DateTimeOffset? EvaluatedAt { get; set; } public DateTimeOffset? AppliedAt { get; set; } public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }
class Material { public Guid Id { get; set; } public Guid UserId { get; set; } public Guid JobId { get; set; } public Guid? ResumeId { get; set; } public string ResumeDraftMarkdown { get; set; } = ""; public string CoverLetterDraftMarkdown { get; set; } = ""; public string CareerOpsCvPdfPath { get; set; } = ""; public string CareerOpsCoverLetterPdfPath { get; set; } = ""; public string AiNotes { get; set; } = ""; public string Status { get; set; } = "Draft"; public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }
class CareerOpsRun { public Guid Id { get; set; } public Guid UserId { get; set; } public Guid? JobId { get; set; } public string RunType { get; set; } = ""; public string Command { get; set; } = ""; public string Arguments { get; set; } = ""; public string WorkingDirectory { get; set; } = ""; public string Status { get; set; } = ""; public string StdOut { get; set; } = ""; public string StdErr { get; set; } = ""; public string ErrorMessage { get; set; } = ""; public DateTimeOffset StartedAt { get; set; } public DateTimeOffset? CompletedAt { get; set; } }
class CareerOpsReport { public Guid Id { get; set; } public Guid UserId { get; set; } public Guid? JobId { get; set; } public string ReportPath { get; set; } = ""; public string ContentMarkdown { get; set; } = ""; public string Summary { get; set; } = ""; public DateTimeOffset CreatedAt { get; set; } public DateTimeOffset UpdatedAt { get; set; } }

static class Passwords
{
    public static string Hash(string password)
    {
        var salt = RandomNumberGenerator.GetBytes(16);
        var hash = Rfc2898DeriveBytes.Pbkdf2(password, salt, 120_000, HashAlgorithmName.SHA256, 32);
        return $"{Convert.ToHexString(salt)}${Convert.ToHexString(hash)}";
    }
    public static bool Verify(string password, string stored)
    {
        var parts = stored.Split('$');
        if (parts.Length != 2) return false;
        var salt = Convert.FromHexString(parts[0]);
        var expected = Convert.FromHexString(parts[1]);
        var actual = Rfc2898DeriveBytes.Pbkdf2(password, salt, 120_000, HashAlgorithmName.SHA256, 32);
        return CryptographicOperations.FixedTimeEquals(actual, expected);
    }
}

static class Tokens
{
    static readonly byte[] Secret = Encoding.UTF8.GetBytes(Environment.GetEnvironmentVariable("CAREER_DASHBOARD_SECRET") ?? "change-me-local-dev-secret");
    public static string Create(Guid userId)
    {
        var payload = Convert.ToBase64String(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(new { uid = userId, exp = DateTimeOffset.UtcNow.AddDays(14).ToUnixTimeSeconds() })));
        var sig = Convert.ToHexString(HMACSHA256.HashData(Secret, Encoding.UTF8.GetBytes(payload)));
        return $"{payload}.{sig}";
    }
    public static Guid? Parse(string token)
    {
        var parts = token.Split('.');
        if (parts.Length != 2) return null;
        var expected = Convert.ToHexString(HMACSHA256.HashData(Secret, Encoding.UTF8.GetBytes(parts[0])));
        if (!CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(expected), Encoding.UTF8.GetBytes(parts[1]))) return null;
        var payload = JsonDocument.Parse(Encoding.UTF8.GetString(Convert.FromBase64String(parts[0]))).RootElement;
        if (payload.GetProperty("exp").GetInt64() < DateTimeOffset.UtcNow.ToUnixTimeSeconds()) return null;
        return payload.GetProperty("uid").GetGuid();
    }
}

interface ICareerOpsService
{
    Task<object> CheckHealthAsync(Guid userId, bool runDoctor);
    Task<object?> SyncUserProfileToCareerOpsAsync(Guid userId);
    Task<object?> SyncResumeToCareerOpsAsync(Guid userId, Guid resumeId);
    Task<object> SyncTrackerToDatabaseAsync(Guid userId);
    Task<object> SyncResultsToDatabaseAsync(Guid userId, Guid? jobId);
    Task<object?> TranslateJobDescriptionAsync(Guid userId, Guid jobId);
    Task<PromptResult?> GenerateCareerOpsPromptAsync(Guid userId, Guid jobId);
    Task<object?> EvaluateJobWithCareerOpsAsync(Guid userId, Guid jobId);
    Task<object?> RunCareerOpsCliAsync(Guid userId, Guid jobId);
    Task<Material?> GenerateCoverLetterAsync(Guid userId, Guid jobId);
    Task<Material?> GenerateTailoredCvAsync(Guid userId, Guid jobId);
    Task<object> BatchEvaluateAsync(Guid userId, List<Guid>? jobIds);
    Task<object> BatchGenerateCoverLettersAsync(Guid userId, List<Guid>? jobIds);
}

class CareerOpsService(AppDb db) : ICareerOpsService
{
    public async Task<object> CheckHealthAsync(Guid userId, bool runDoctor)
    {
        var settings = await db.Settings.SingleAsync();
        var rootPath = ResolveCareerOpsRoot(settings);
        var checks = new Dictionary<string, object?>
        {
            ["rootExists"] = Directory.Exists(rootPath),
            ["packageJsonExists"] = File.Exists(Path.Combine(rootPath, "package.json")),
            ["cvExists"] = File.Exists(CareerOpsPath(settings, settings.DefaultCvPath)),
            ["profileExists"] = File.Exists(CareerOpsPath(settings, settings.ProfilePath)),
            ["trackerExists"] = File.Exists(CareerOpsPath(settings, settings.TrackerPath)),
            ["reportsExists"] = Directory.Exists(CareerOpsPath(settings, settings.ReportsPath)),
            ["outputExists"] = Directory.Exists(CareerOpsPath(settings, settings.OutputPath))
        };
        var ok = Directory.Exists(rootPath) && checks.Values.OfType<bool>().All(value => value);
        var stdout = "";
        var stderr = "";
        int? exitCode = null;
        if (runDoctor && Directory.Exists(rootPath))
        {
            var result = await RunProcess(settings.NpmCommand, "run doctor", rootPath);
            stdout = result.StdOut;
            stderr = result.StdErr;
            exitCode = result.ExitCode;
            ok = result.ExitCode == 0;
        }
        await AddRun(userId, runDoctor ? "HealthDoctor" : "HealthCheck", ok ? "Succeeded" : "Failed", stdout: stdout, stderr: stderr, errorMessage: ok ? "" : "Career-Ops is not fully configured.");
        await db.SaveChangesAsync();
        return new
        {
            ok,
            configured = Directory.Exists(rootPath),
            rootPath,
            message = Directory.Exists(rootPath) ? "Career-Ops root is configured." : "Career-Ops is not configured. Please set CareerOps:RootPath in appsettings.",
            checks,
            doctor = runDoctor ? new { exitCode, stdout, stderr } : null
        };
    }

    public async Task<object?> SyncUserProfileToCareerOpsAsync(Guid userId)
    {
        var user = await db.Users.FindAsync(userId);
        var profile = await db.UserProfiles.FirstOrDefaultAsync(item => item.UserId == userId);
        if (user is null || profile is null) return null;
        var settings = await db.Settings.SingleAsync();
        var path = CareerOpsPath(settings, settings.ProfilePath);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var yaml = $"""
display_name: "{EscapeYaml(user.DisplayName)}"
email: "{EscapeYaml(user.Email)}"
preferred_language: "{EscapeYaml(user.PreferredLanguage)}"
current_title: "{EscapeYaml(profile.CurrentTitle)}"
target_titles: {profile.TargetTitlesJson}
target_locations: {profile.TargetLocationsJson}
core_skills: {profile.CoreSkillsJson}
career_story: |
  {BlockYaml(profile.CareerStory)}
strengths: |
  {BlockYaml(profile.Strengths)}
weaknesses: |
  {BlockYaml(profile.Weaknesses)}
avoid_roles: |
  {BlockYaml(profile.AvoidRoles)}
job_search_goal: |
  {BlockYaml(profile.JobSearchGoal)}
""";
        await File.WriteAllTextAsync(path, yaml);
        await AddRun(userId, "SyncProfile", "Succeeded", stdout: $"Profile synced to {path}");
        await db.SaveChangesAsync();
        return new { path };
    }

    public async Task<object?> SyncResumeToCareerOpsAsync(Guid userId, Guid resumeId)
    {
        var resume = await db.Resumes.FirstOrDefaultAsync(item => item.Id == resumeId && item.UserId == userId);
        if (resume is null) return null;
        var settings = await db.Settings.SingleAsync();
        var cvPath = CareerOpsPath(settings, settings.DefaultCvPath);
        Directory.CreateDirectory(Path.GetDirectoryName(cvPath)!);
        if (File.Exists(cvPath))
        {
            var backupPath = $"{cvPath}.{DateTimeOffset.UtcNow:yyyyMMddHHmmss}.bak";
            File.Copy(cvPath, backupPath, overwrite: true);
        }
        await File.WriteAllTextAsync(cvPath, resume.ContentMarkdown);
        resume.SyncedToCareerOps = true;
        resume.UpdatedAt = DateTimeOffset.UtcNow;
        await AddRun(userId, "SyncResume", "Succeeded", stdout: $"Resume synced to {cvPath}");
        await db.SaveChangesAsync();
        return new { path = cvPath };
    }

    public async Task<object?> TranslateJobDescriptionAsync(Guid userId, Guid jobId)
    {
        var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == jobId && item.UserId == userId);
        var user = await db.Users.FindAsync(userId);
        if (job is null) return null;
        var target = user?.PreferredLanguage ?? "zh-CN";
        var prompt = $"Translate this job description into {target}.\n\nRules:\n- Keep technical terms in English.\n- Keep company names unchanged.\n- Do not summarize.\n- Preserve bullet structure.\n\nJD:\n{job.OriginalDescription}\n";
        var settings = await db.Settings.SingleAsync();
        var promptPath = CareerOpsPath(settings, $"prompts/translate-jd-{jobId.ToString()[..8]}.md");
        Directory.CreateDirectory(Path.GetDirectoryName(promptPath)!);
        await File.WriteAllTextAsync(promptPath, prompt);
        job.TranslatedDescription = $"[Manual translation required: {target}]\nPrompt saved at: {promptPath}\n\n{prompt}";
        job.TranslationLanguage = target;
        job.UpdatedAt = DateTimeOffset.UtcNow;
        await AddRun(userId, "TranslateJobDescription", "Failed", jobId, stdout: $"Manual translation prompt generated at {promptPath}", errorMessage: "AI API key is not configured");
        await db.SaveChangesAsync();
        return new { job, mode = "manualFallback", promptPath };
    }

    public async Task<PromptResult?> GenerateCareerOpsPromptAsync(Guid userId, Guid jobId)
    {
        var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == jobId && item.UserId == userId);
        var profile = await db.UserProfiles.FirstOrDefaultAsync(item => item.UserId == userId);
        var user = await db.Users.FindAsync(userId);
        if (job is null) return null;
        var prompt = $"""
You are working inside the career-ops project.

Please evaluate the following job for my profile and CV.

Use the existing Career-Ops evaluation workflow.
Generate:
1. structured evaluation
2. fit score / grade
3. recommendation
4. tailored CV suggestions
5. cover letter draft if appropriate
6. tracker entry
7. report file

Important:
- Do not submit any application.
- I will review everything manually.
- If the role is weak, recommend skip.
- If the role is acceptable but not special, mark it as MassApply.
- If the role is highly aligned, mark it as Priority.

Job URL:
{job.SourceUrl}

Job Description:
{job.OriginalDescription}

My target:
{JsonSerializer.Serialize(new { user?.DisplayName, user?.PreferredLanguage, profile?.CurrentTitle, profile?.TargetTitlesJson, profile?.TargetLocationsJson, profile?.CoreSkillsJson, profile?.CareerStory, profile?.JobSearchGoal })}

Output should be saved into Career-Ops reports/output/tracker according to the project conventions.
""";
        var settings = await db.Settings.SingleAsync();
        var promptPath = CareerOpsPath(settings, $"prompts/evaluate-{Slug(job.Company)}-{Slug(job.Title)}-{job.Id.ToString()[..8]}.md");
        Directory.CreateDirectory(Path.GetDirectoryName(promptPath)!);
        await File.WriteAllTextAsync(promptPath, prompt);
        await AddRun(userId, "GeneratePrompt", "Succeeded", jobId, stdout: $"Prompt generated at {promptPath}");
        await db.SaveChangesAsync();
        return new PromptResult(prompt, promptPath);
    }

    public async Task<object?> EvaluateJobWithCareerOpsAsync(Guid userId, Guid jobId)
    {
        var prompt = await GenerateCareerOpsPromptAsync(userId, jobId);
        if (prompt is null) return null;
        var job = await db.Jobs.FirstAsync(item => item.Id == jobId && item.UserId == userId);
        job.Status = "Evaluating";
        job.UpdatedAt = DateTimeOffset.UtcNow;
        await db.SaveChangesAsync();
        return new { mode = "manualFallback", reason = "Career-Ops prompt generated for manual or CLI execution.", prompt.prompt, prompt.promptPath, job };
    }

    public async Task<object?> RunCareerOpsCliAsync(Guid userId, Guid jobId)
    {
        var prompt = await GenerateCareerOpsPromptAsync(userId, jobId);
        if (prompt is null) return null;
        return new { mode = "manualFallback", reason = "CLI runner is scaffolded; use manual prompt until Career-Ops CLI command is confirmed.", prompt.prompt, prompt.promptPath };
    }

    public async Task<Material?> GenerateCoverLetterAsync(Guid userId, Guid jobId)
    {
        var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == jobId && item.UserId == userId);
        if (job is null) return null;
        var material = await CreateCoverMaterial(userId, job);
        await AddRun(userId, "GenerateCoverLetter", "Succeeded", jobId, stdout: "Local fallback cover letter generated");
        await db.SaveChangesAsync();
        return material;
    }

    public async Task<Material?> GenerateTailoredCvAsync(Guid userId, Guid jobId)
    {
        var job = await db.Jobs.FirstOrDefaultAsync(item => item.Id == jobId && item.UserId == userId);
        if (job is null) return null;
        var resume = (await db.Resumes.Where(item => item.UserId == userId).ToListAsync()).OrderByDescending(item => item.IsDefault).ThenByDescending(item => item.UpdatedAt).FirstOrDefault();
        var notes = $"""
# Tailored CV Notes

Role: {job.Title}
Company: {job.Company}
Match score: {job.MatchScore}
Recommendation: {job.Recommendation}

Suggested adjustments:
- Lead with skills that overlap the job description.
- Mirror the role title and core keywords where truthful.
- Keep application submission manual after review.

Known gaps:
{string.Join("\n", ReadJsonList(job.GapsJson).Select(item => $"- {item}"))}
""";
        var now = DateTimeOffset.UtcNow;
        var material = new Material
        {
            Id = Guid.NewGuid(),
            UserId = userId,
            JobId = jobId,
            ResumeId = resume?.Id,
            ResumeDraftMarkdown = $"{resume?.ContentMarkdown ?? ""}\n\n{notes}".Trim(),
            CoverLetterDraftMarkdown = "",
            AiNotes = "Tailored CV notes generated locally from the evaluation result. Review manually before applying.",
            Status = "NeedsReview",
            CreatedAt = now,
            UpdatedAt = now
        };
        db.Materials.Add(material);
        job.Status = job.Status == "Applied" ? job.Status : "ReadyToApply";
        job.UpdatedAt = now;
        await AddRun(userId, "GenerateTailoredCv", "Succeeded", jobId, stdout: "Local fallback tailored CV notes generated");
        await db.SaveChangesAsync();
        return material;
    }

    public async Task<object> BatchEvaluateAsync(Guid userId, List<Guid>? jobIds)
    {
        var query = db.Jobs.Where(item => item.UserId == userId);
        var requestedIds = jobIds ?? [];
        if (requestedIds.Count > 0) query = query.Where(item => requestedIds.Contains(item.Id));
        else query = query.Where(item => item.Tag == "MassApply" || item.Tag == "Priority");
        var jobs = await query.ToListAsync();
        var results = new List<object>();
        foreach (var job in jobs)
        {
            var prompt = await GenerateCareerOpsPromptAsync(userId, job.Id);
            job.Status = "Evaluating";
            job.UpdatedAt = DateTimeOffset.UtcNow;
            results.Add(new { jobId = job.Id, mode = "manualFallback", promptPath = prompt?.promptPath });
        }
        await AddRun(userId, "BatchEvaluate", "Succeeded", stdout: $"Generated {results.Count} evaluation prompts");
        await db.SaveChangesAsync();
        return new { count = results.Count, results };
    }

    public async Task<object> BatchGenerateCoverLettersAsync(Guid userId, List<Guid>? jobIds)
    {
        var query = db.Jobs.Where(item => item.UserId == userId);
        var requestedIds = jobIds ?? [];
        if (requestedIds.Count > 0) query = query.Where(item => requestedIds.Contains(item.Id));
        else query = query.Where(item => item.Tag == "MassApply" && item.Status != "Applied");
        var jobs = await query.ToListAsync();
        var created = new List<Guid>();
        foreach (var job in jobs)
        {
            var material = await CreateCoverMaterial(userId, job);
            created.Add(material.Id);
        }
        await AddRun(userId, "BatchGenerateCoverLetters", "Succeeded", stdout: $"Generated {created.Count} cover letter drafts");
        await db.SaveChangesAsync();
        return new { count = created.Count, materialIds = created };
    }

    public async Task<object> SyncTrackerToDatabaseAsync(Guid userId)
    {
        var settings = await db.Settings.SingleAsync();
        var trackerPath = CareerOpsPath(settings, settings.TrackerPath);
        var imported = 0;
        var updated = 0;
        var errors = new List<string>();
        if (!File.Exists(trackerPath))
        {
            await AddRun(userId, "SyncTracker", "Failed", stdout: "Tracker file not found", errorMessage: trackerPath);
            await db.SaveChangesAsync();
            return new { imported, updated, errors = new[] { $"Tracker not found: {trackerPath}" } };
        }
        var blocks = (await File.ReadAllTextAsync(trackerPath)).Split("\n## ", StringSplitOptions.RemoveEmptyEntries);
        foreach (var rawBlock in blocks)
        {
            try
            {
                var block = rawBlock.StartsWith("## ") ? rawBlock : $"## {rawBlock}";
                var lines = block.Split('\n');
                var heading = lines.FirstOrDefault(line => line.StartsWith("## "))?.TrimStart('#', ' ').Trim() ?? "Career-Ops Job";
                var urlMatch = System.Text.RegularExpressions.Regex.Match(block, @"https?://\S+");
                var scoreMatch = System.Text.RegularExpressions.Regex.Match(block, @"(?im)^\s*(?:score|match|fit)\s*[:=-]\s*(\d{1,3})\b");
                var gradeMatch = System.Text.RegularExpressions.Regex.Match(block, @"(?im)^\s*grade\s*[:=-]\s*([A-F])\b");
                var statusMatch = System.Text.RegularExpressions.Regex.Match(block, @"(?im)^\s*status\s*[:=-]\s*([A-Za-z]+)\b");
                var companyTitle = heading.Split(" - ", 2, StringSplitOptions.TrimEntries);
                var company = companyTitle.Length == 2 ? companyTitle[0] : "";
                var title = companyTitle.Length == 2 ? companyTitle[1] : heading;
                var url = urlMatch.Success ? urlMatch.Value.TrimEnd(')', '.', ',') : "";
                var existing = string.IsNullOrWhiteSpace(url)
                    ? await db.Jobs.FirstOrDefaultAsync(item => item.UserId == userId && item.Title == title && item.Company == company)
                    : await db.Jobs.FirstOrDefaultAsync(item => item.UserId == userId && item.SourceUrl == url);
                if (existing is null)
                {
                    existing = new Job
                    {
                        Id = Guid.NewGuid(),
                        UserId = userId,
                        Source = "CareerOpsScanner",
                        SourceUrl = url,
                        ApplyUrl = url,
                        Title = title,
                        Company = company,
                        OriginalDescription = block,
                        CareerOpsTrackerId = Slug(heading),
                        Status = "Imported",
                        FoundAt = DateTimeOffset.UtcNow,
                        CreatedAt = DateTimeOffset.UtcNow,
                        UpdatedAt = DateTimeOffset.UtcNow
                    };
                    db.Jobs.Add(existing);
                    imported++;
                }
                else
                {
                    existing.OriginalDescription = string.IsNullOrWhiteSpace(existing.OriginalDescription) ? block : existing.OriginalDescription;
                    existing.UpdatedAt = DateTimeOffset.UtcNow;
                    updated++;
                }
                if (scoreMatch.Success) existing.MatchScore = int.Parse(scoreMatch.Groups[1].Value);
                if (gradeMatch.Success) existing.MatchGrade = gradeMatch.Groups[1].Value.ToUpperInvariant();
                if (statusMatch.Success) existing.Status = NormalizeStatus(statusMatch.Groups[1].Value);
            }
            catch (Exception ex)
            {
                errors.Add(ex.Message);
            }
        }
        await AddRun(userId, "SyncTracker", errors.Count == 0 ? "Succeeded" : "Failed", stdout: $"imported {imported}; updated {updated}", errorMessage: string.Join("\n", errors));
        await db.SaveChangesAsync();
        return new { imported, updated, errors };
    }

    public async Task<object> SyncResultsToDatabaseAsync(Guid userId, Guid? jobId)
    {
        var targetJobs = await db.Jobs.Where(item => item.UserId == userId && (jobId == null || item.Id == jobId)).ToListAsync();
        if (jobId is not null && targetJobs.Count == 0) return new { reportsSynced = 0, outputsLinked = 0, errors = new[] { "Job not found" } };
        var settings = await db.Settings.SingleAsync();
        var reportsDir = CareerOpsPath(settings, settings.ReportsPath);
        var outputDir = CareerOpsPath(settings, settings.OutputPath);
        var synced = 0;
        var outputs = 0;
        if (Directory.Exists(reportsDir))
        {
            foreach (var path in Directory.EnumerateFiles(reportsDir, "*.md", SearchOption.AllDirectories))
            {
                var content = await File.ReadAllTextAsync(path);
                var job = targetJobs.FirstOrDefault(item =>
                    (!string.IsNullOrWhiteSpace(item.SourceUrl) && content.Contains(item.SourceUrl, StringComparison.OrdinalIgnoreCase)) ||
                    (!string.IsNullOrWhiteSpace(item.Title) && content.Contains(item.Title, StringComparison.OrdinalIgnoreCase)));
                if (job is null) continue;
                var scoreMatch = System.Text.RegularExpressions.Regex.Match(content, @"(?im)^\s*(?:score|match|fit)\s*[:=-]\s*(\d{1,3})\b");
                var gradeMatch = System.Text.RegularExpressions.Regex.Match(content, @"(?im)^\s*grade\s*[:=-]\s*([A-F])\b");
                var recMatch = System.Text.RegularExpressions.Regex.Match(content, @"(?im)^\s*recommendation\s*[:=-]\s*(MassApply|Mass Apply|Priority|Skip)\b");
                var summary = string.Join("\n", content.Split('\n').Where(line => !string.IsNullOrWhiteSpace(line) && !line.TrimStart().StartsWith('#')).Take(8));
                if (scoreMatch.Success) job.MatchScore = int.Parse(scoreMatch.Groups[1].Value);
                if (gradeMatch.Success) job.MatchGrade = gradeMatch.Groups[1].Value.ToUpperInvariant();
                if (recMatch.Success)
                {
                    var rec = recMatch.Groups[1].Value.Replace(" ", "");
                    job.Recommendation = rec;
                    job.Tag = rec;
                }
                job.MatchSummary = summary;
                job.CareerOpsReportPath = path;
                if (job.Status is "Found" or "Imported" or "Evaluating")
                {
                    job.Status = "Evaluated";
                }
                job.EvaluatedAt ??= DateTimeOffset.UtcNow;
                job.UpdatedAt = DateTimeOffset.UtcNow;
                db.CareerOpsReports.Add(new CareerOpsReport
                {
                    Id = Guid.NewGuid(),
                    UserId = userId,
                    JobId = job.Id,
                    ReportPath = path,
                    ContentMarkdown = content,
                    Summary = summary,
                    CreatedAt = DateTimeOffset.UtcNow,
                    UpdatedAt = DateTimeOffset.UtcNow
                });
                synced++;
            }
        }
        if (Directory.Exists(outputDir))
        {
            foreach (var path in Directory.EnumerateFiles(outputDir, "*.*", SearchOption.AllDirectories)
                         .Where(path => new[] { ".pdf", ".html", ".htm", ".md" }.Contains(Path.GetExtension(path), StringComparer.OrdinalIgnoreCase)))
            {
                var fileText = Path.GetFileNameWithoutExtension(path);
                var job = targetJobs.FirstOrDefault(item =>
                    (!string.IsNullOrWhiteSpace(item.Title) && fileText.Contains(Slug(item.Title), StringComparison.OrdinalIgnoreCase)) ||
                    (!string.IsNullOrWhiteSpace(item.Company) && fileText.Contains(Slug(item.Company), StringComparison.OrdinalIgnoreCase)));
                if (job is null) continue;
                job.CareerOpsOutputPath = path;
                job.UpdatedAt = DateTimeOffset.UtcNow;
                outputs++;
            }
        }
        await AddRun(userId, "SyncResults", "Succeeded", jobId, stdout: $"reports {synced}; outputs {outputs}");
        await db.SaveChangesAsync();
        return new { imported = 0, updated = 0, reportsSynced = synced, outputsLinked = outputs, errors = Array.Empty<string>() };
    }

    async Task<Material> CreateCoverMaterial(Guid userId, Job job)
    {
        var templates = await db.CoverLetterTemplates.Where(item => item.UserId == userId).ToListAsync();
        var template = templates.OrderByDescending(item => item.IsDefault).ThenByDescending(item => item.UpdatedAt).FirstOrDefault();
        var resumes = await db.Resumes.Where(item => item.UserId == userId).ToListAsync();
        var resume = resumes.OrderByDescending(item => item.IsDefault).ThenByDescending(item => item.UpdatedAt).FirstOrDefault();
        var draft = (template?.ContentMarkdown ?? "Dear Hiring Team,\n\nI am interested in the {{title}} role at {{company}}.")
            .Replace("{{title}}", job.Title)
            .Replace("{{company}}", job.Company)
            .Replace("{{location}}", job.Location);
        var now = DateTimeOffset.UtcNow;
        var material = new Material
        {
            Id = Guid.NewGuid(),
            UserId = userId,
            JobId = job.Id,
            ResumeId = resume?.Id,
            ResumeDraftMarkdown = resume?.ContentMarkdown ?? "",
            CoverLetterDraftMarkdown = draft,
            AiNotes = "Generated locally from the default cover letter template. Review manually before applying.",
            Status = "NeedsReview",
            CreatedAt = now,
            UpdatedAt = now
        };
        db.Materials.Add(material);
        job.Status = job.Status == "Applied" ? job.Status : "ReadyToApply";
        job.UpdatedAt = now;
        return material;
    }

    async Task AddRun(Guid userId, string type, string status, Guid? jobId = null, string stdout = "", string stderr = "", string errorMessage = "")
    {
        db.CareerOpsRuns.Add(new CareerOpsRun
        {
            Id = Guid.NewGuid(),
            UserId = userId,
            JobId = jobId,
            RunType = type,
            Status = status,
            StdOut = stdout,
            StdErr = stderr,
            ErrorMessage = errorMessage,
            StartedAt = DateTimeOffset.UtcNow,
            CompletedAt = DateTimeOffset.UtcNow
        });
        await Task.CompletedTask;
    }

    static string CareerOpsPath(Setting settings, string relative)
    {
        var root = ResolveCareerOpsRoot(settings);
        return Path.GetFullPath(Path.Combine(root, relative));
    }

    static string ResolveCareerOpsRoot(Setting settings)
    {
        return Path.IsPathRooted(settings.CareerOpsRootPath)
            ? Path.GetFullPath(settings.CareerOpsRootPath)
            : Path.GetFullPath(settings.CareerOpsRootPath);
    }

    static async Task<ProcessRunResult> RunProcess(string command, string arguments, string workingDirectory)
    {
        try
        {
            var startInfo = new ProcessStartInfo
            {
                FileName = command,
                Arguments = arguments,
                WorkingDirectory = workingDirectory,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false
            };
            using var process = Process.Start(startInfo);
            if (process is null) return new ProcessRunResult(-1, "", "Process failed to start.");
            var stdout = await process.StandardOutput.ReadToEndAsync();
            var stderr = await process.StandardError.ReadToEndAsync();
            await process.WaitForExitAsync();
            return new ProcessRunResult(process.ExitCode, stdout, stderr);
        }
        catch (Exception ex)
        {
            return new ProcessRunResult(-1, "", ex.Message);
        }
    }

    static IReadOnlyList<string> ReadJsonList(string value)
    {
        try { return JsonSerializer.Deserialize<List<string>>(value) ?? []; }
        catch { return []; }
    }

    static string NormalizeStatus(string value)
    {
        return value.Trim().ToLowerInvariant() switch
        {
            "found" => "Found",
            "imported" => "Imported",
            "evaluating" => "Evaluating",
            "evaluated" => "Evaluated",
            "readytoapply" or "ready" => "ReadyToApply",
            "applied" => "Applied",
            "interviewing" or "interview" => "Interviewing",
            "rejected" => "Rejected",
            "offer" => "Offer",
            "archived" => "Archived",
            _ => "Imported"
        };
    }

    static string EscapeYaml(string value) => value.Replace("\\", "\\\\").Replace("\"", "\\\"");
    static string BlockYaml(string value) => string.Join("\n  ", (value ?? "").Replace("\r\n", "\n").Split('\n'));
    static string Slug(string value)
    {
        var chars = value.ToLowerInvariant().Select(ch => char.IsLetterOrDigit(ch) ? ch : '-').ToArray();
        return string.Join('-', new string(chars).Split('-', StringSplitOptions.RemoveEmptyEntries));
    }
}
