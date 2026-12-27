import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const artifactDir = path.resolve(process.cwd(), "..", "screenshots", "interactive-demo");
const backendDir = path.resolve(process.cwd(), "..", "backend");
const python = process.env.TWIGGY_BACKEND_PYTHON;
mkdirSync(artifactDir, { recursive: true });
let createdUserId = "";
let browserErrors: string[] = [];
let failedRequests: string[] = [];

function databaseUserAction(action: "orders" | "delete", userId: string): string {
  if (!python || !userId) throw new Error("Local verification helper is not configured.");
  const script = [
    "import sys, uuid",
    "from sqlalchemy import func, select",
    "from app.database import new_session",
    "from app.models import Order, User",
    "user_id = uuid.UUID(sys.argv[2])",
    "with new_session() as db:",
    "    if sys.argv[1] == 'orders':",
    "        print(db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id)))",
    "    else:",
    "        user = db.get(User, user_id)",
    "        if user is not None:",
    "            db.delete(user)",
    "            db.commit()",
    "        print('cleaned')",
  ].join("\n");
  try {
    return execFileSync(python, ["-c", script, action, userId], {
      cwd: backendDir,
      env: { ...process.env, JWT_SECRET: process.env.JWT_SECRET ?? randomBytes(48).toString("base64url") },
      encoding: "utf8", stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    throw new Error("The isolated local database verification helper failed.");
  }
}

async function send(page: Page, message: string) {
  const composer = page.getByRole("textbox", { name: "Message Twiggy Genie" });
  await composer.fill(message);
  await page.getByRole("button", { name: "Send message" }).click();
}

test.beforeEach(async ({ page }) => {
  browserErrors = [];
  failedRequests = [];
  page.on("console", (message) => {
    if (message.type() === "error") browserErrors.push(message.text());
  });
  page.on("pageerror", (error) => browserErrors.push(error.name));
  page.on("requestfailed", (request) => {
    if (request.failure()?.errorText !== "net::ERR_ABORTED") failedRequests.push(request.url());
  });
});

test.afterEach(async ({ page }) => {
  if (createdUserId) {
    databaseUserAction("delete", createdUserId);
    createdUserId = "";
  }
  expect(browserErrors).toEqual([]);
  expect(failedRequests).toEqual([]);
  await page.close().catch(() => undefined);
});

test("registration through order status works in the real local deterministic demo", async ({ page }) => {
  if (!python) throw new Error("Set TWIGGY_BACKEND_PYTHON to the backend virtualenv interpreter.");
  const email = `twiggy-demo-${Date.now()}-${Math.floor(Math.random() * 1_000_000)}@gmail.com`;
  const password = `LocalDemo-${Date.now()}-Pass!`;

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your next favourite is close." })).toBeVisible();
  await page.screenshot({ path: path.join(artifactDir, "01-authentication.png"), fullPage: true });
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByLabel("Your city").selectOption("Bengaluru");
  await page.getByLabel("Food preference").selectOption("veg");
  await page.getByLabel("Order budget (₹)").fill("500");
  await page.getByLabel("Delivery address").fill("42 Sample Road, Bengaluru");
  const signupResponse = page.waitForResponse((response) =>
    response.url().includes("/api/auth/signup"));
  await page.getByRole("button", { name: /Create my account/ }).click();
  const signup = await signupResponse;
  if (!signup.ok()) {
    const body = await signup.json().catch(() => null) as { detail?: unknown } | null;
    const details = Array.isArray(body?.detail)
      ? body.detail.map((entry) => {
        const issue = entry as { loc?: unknown; type?: unknown; msg?: unknown };
        return { loc: issue.loc, type: issue.type, msg: issue.msg };
      })
      : body?.detail;
    throw new Error(`Signup returned HTTP ${signup.status()}: ${JSON.stringify(details)}`);
  }

  await expect(page.getByText("LOCAL DEMO · deterministic")).toBeVisible();
  const jwt = await page.evaluate(() => sessionStorage.getItem("twiggy_token"));
  if (!jwt) throw new Error("The application did not retain the authenticated local session.");
  const claims = JSON.parse(Buffer.from(jwt.split(".")[1], "base64url").toString("utf8")) as { sub?: string };
  if (!claims.sub) throw new Error("The local session has no user subject.");
  createdUserId = claims.sub;
  await expect(page.getByRole("heading", { name: "What sounds good today?" })).toBeVisible();
  await page.screenshot({ path: path.join(artifactDir, "02-welcome.png"), fullPage: true });

  await page.getByRole("button", { name: /Show vegetarian restaurants/ }).click();
  await expect(page.getByRole("region", { name: "Restaurant recommendations" })).toBeVisible();
  await expect(page.locator(".restaurant-card").first()).toBeVisible();
  await page.screenshot({ path: path.join(artifactDir, "03-restaurants.png"), fullPage: true });

  await page.getByRole("button", { name: /Explore menu/ }).first().click();
  await expect(page.getByRole("region", { name: "Dish recommendations" })).toBeVisible();
  await expect(page.locator(".dish-card").first()).toBeVisible();
  await page.getByRole("button", { name: /Add$/ }).first().click();
  await expect(page.getByRole("status")).toContainText("added to your cart");
  await expect(page.locator(".cart-line")).toHaveCount(1);
  await page.screenshot({ path: path.join(artifactDir, "04-menu-and-cart.png"), fullPage: true });

  await page.getByRole("button", { name: /Review order/ }).click();
  await expect(page.getByRole("region", { name: "Order preview" })).toBeVisible();
  await expect(page.getByText("Nothing is placed until you choose to confirm.")).toBeVisible();
  await page.screenshot({ path: path.join(artifactDir, "05-order-preview.png"), fullPage: true });

  await page.getByRole("button", { name: /Yes, place my order/ }).click();
  await expect(page.getByText(/Order placed:/).first()).toBeVisible();
  await expect(page.locator(".toast")).toHaveCount(0);
  expect(databaseUserAction("orders", createdUserId)).toBe("1");
  await page.screenshot({ path: path.join(artifactDir, "06-order-confirmed.png"), fullPage: true });

  await send(page, "yes");
  await expect(page.getByText(/That order was already placed/).first()).toBeVisible();
  expect(databaseUserAction("orders", createdUserId)).toBe("1");

  await send(page, "Track my order");
  await expect(page.getByText(/Your order is/)).toBeVisible();
  await send(page, "Please cancel my order");
  await expect(page.getByText(/CANCELLED/)).toBeVisible();
  await page.screenshot({ path: path.join(artifactDir, "07-order-status.png"), fullPage: true });

  const conversationButtons = page.getByRole("navigation", { name: "Conversations" }).locator(".conversation-select");
  await expect(conversationButtons).toHaveCount(1);
  await page.locator(".new-chat").click();
  await expect(page.getByRole("navigation", { name: "Conversations" }).locator(".conversation-select")).toHaveCount(2);
  await page.getByRole("navigation", { name: "Conversations" }).locator(".conversation-select").nth(1).click();
  await expect(page.getByText(/CANCELLED/)).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator(".sidebar").evaluate((element) => element.getBoundingClientRect().right))
    .toBeLessThanOrEqual(0);
  const mobileWidth = await page.evaluate(() => ({
    document: document.documentElement.scrollWidth,
    overflowing: [...document.querySelectorAll("body *")]
      .map((element) => {
        const rect = element.getBoundingClientRect();
        return { tag: element.tagName, className: typeof element.className === "string" ? element.className : "",
          left: Math.round(rect.left), right: Math.round(rect.right), width: Math.round(rect.width) };
      })
      .filter((element) => element.right > window.innerWidth && element.width > 0)
      .slice(0, 8),
  }));
  expect(mobileWidth.document, JSON.stringify(mobileWidth.overflowing)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: path.join(artifactDir, "08-mobile-conversation.png"), fullPage: true });
  await page.reload();
  await expect(page.getByText("LOCAL DEMO · deterministic")).toBeVisible();
  await page.getByRole("button", { name: "Open conversations" }).click();
  await page.getByRole("navigation", { name: "Conversations" }).locator(".conversation-select").nth(1).click();
  await expect(page.getByText(/CANCELLED/)).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Email address")).toBeVisible();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: /Sign in/ }).click();
  await expect(page.getByText("LOCAL DEMO · deterministic")).toBeVisible();
  await page.getByRole("button", { name: "Open conversations" }).click();
  await page.getByRole("navigation", { name: "Conversations" }).locator(".conversation-select").nth(1).click();
  await expect(page.getByText(/CANCELLED/)).toBeVisible();
});
