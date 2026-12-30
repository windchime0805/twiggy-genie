import { expect, test, type Page } from "@playwright/test";

const cart = { restaurant_id: "R001", items: [{ dish_id: "D001", name: "Veg dum biryani", unit_price: 228, quantity: 2 }], total: 456, warnings: [] };
const restaurant = { restaurant_id: "R001", name: "Cedar Kitchen", city: "Bengaluru", cuisine: "Biryani", rating: 4.7,
  price_band: 300, is_open: true, eta_minutes: 24, image_url: "https://images.example.test/cedar.jpg", top_dishes: [
    { dish_id: "D001", name: "Veg dum biryani", price: 228, veg_type: "veg", jain_friendly: false, spice_level: 2, allergens: [], rating: 4.6, prep_minutes: 20 },
  ] };
const conversation = { id: "chat-1", title: "Dinner ideas", created_at: "2026-01-01", updated_at: "2026-01-01" };

async function mockApi(page: Page) {
  const history = Array.from({ length: 20 }, (_, index) => ({
    role: index % 2 === 0 ? "user" : "assistant",
    created_at: `2026-01-02T00:${String(index).padStart(2, "0")}:00Z`,
    content: index % 2 === 0 ? `Show me dinner option ${index + 1}` : `## Dinner idea ${index + 1}\nA **warm** meal with *fresh* ingredients for ₹228.`,
  }));
  history.push({ role: "assistant", created_at: "2026-01-03T00:00:00Z", content: "A trusted restaurant pick.", response: {
    conversation_id: "chat-1", message: "A trusted restaurant pick.", status: "completed", intent: "restaurant_search", actions: [],
    recommendations: [restaurant], cart: null, confirmation: null, warnings: [], usage: { input_tokens: null, output_tokens: null, tool_calls: 0 },
  } });

  await page.addInitScript(() => sessionStorage.setItem("twiggy_token", "local-ui-test-token"));
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/profile") return route.fulfill({ json: { city: "Bengaluru", diet: "veg", budget: 500, allergens: [], address: "Test road" } });
    if (path === "/api/genie/mode") return route.fulfill({ json: { mode: "demo" } });
    if (path === "/api/genie/conversations") return route.fulfill({ json: [conversation] });
    if (path === "/api/genie/conversations/chat-1") return route.fulfill({ json: { ...conversation, messages: history } });
    if (path === "/api/cart") return route.fulfill({ json: cart });
    if (path === "/api/genie/chat" && request.method() === "POST") return route.fulfill({ json: {
      conversation_id: "chat-1", message: "Please review your cart.", status: "awaiting_confirmation", intent: "checkout_preview", actions: [],
      recommendations: [], cart: null, confirmation: { restaurant_name: "Cedar Kitchen", total: 456,
        items: [{ name: "Veg dum biryani", quantity: 2, unit_price: 228 }] }, warnings: [],
      usage: { input_tokens: null, output_tokens: null, tool_calls: 0 },
    } });
    return route.fulfill({ json: cart });
  });
  await page.route("https://images.example.test/**", (route) => route.fulfill({ status: 404, body: "missing" }));
}

test("theme, fixed conversation layout, cards, mobile cart drawer, and safe review flow", async ({ page }) => {
  await mockApi(page);
  await page.setViewportSize({ width: 1280, height: 820 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Dinner idea 20" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Restaurant recommendations" })).toBeVisible();

  const sidebar = page.locator(".sidebar");
  const rail = page.locator(".order-rail");
  const chat = page.locator(".chat-scroll");
  const composer = page.locator(".composer");
  await expect.poll(() => chat.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  await expect.poll(() => chat.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  const finalCard = await page.locator(".recommendation-card").last().boundingBox();
  const chatBounds = await chat.boundingBox();
  if (!finalCard || !chatBounds) throw new Error("The recommendation card or chat viewport has no layout bounds.");
  expect(finalCard.y + finalCard.height).toBeLessThanOrEqual(chatBounds.y + chatBounds.height);
  const before = await Promise.all([sidebar.boundingBox(), rail.boundingBox(), composer.boundingBox()]);
  await chat.evaluate((element) => { element.scrollTop = 0; });
  await expect.poll(() => chat.evaluate((element) => element.scrollTop)).toBe(0);
  const after = await Promise.all([sidebar.boundingBox(), rail.boundingBox(), composer.boundingBox()]);
  expect(after[0]?.y).toBe(before[0]?.y);
  expect(after[1]?.y).toBe(before[1]?.y);
  expect(after[2]?.y).toBe(before[2]?.y);
  expect(before[2]!.y + before[2]!.height).toBeGreaterThan(740);

  await page.getByRole("button", { name: "Switch to night mode" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "night");
  await page.reload();
  await expect(page.getByRole("button", { name: "Switch to day mode" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".recommendation-art img")).toHaveCount(0);
  await expect(page.locator(".recommendation-art")).toContainText("C");

  await page.setViewportSize({ width: 820, height: 900 });
  await page.getByRole("button", { name: "Open conversations" }).click();
  await expect(page.locator(".sidebar")).toHaveClass(/sidebar-open/);
  await page.locator(".mobile-scrim").click({ position: { x: 400, y: 500 } });
  await expect(page.locator(".sidebar")).not.toHaveClass(/sidebar-open/);
  await page.getByRole("button", { name: "Open conversations" }).click();
  await expect(page.locator(".sidebar")).toHaveClass(/sidebar-open/);
  await page.keyboard.press("Escape");
  await expect(page.locator(".sidebar")).not.toHaveClass(/sidebar-open/);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: "Open cart, 2 items" })).toBeVisible();
  await page.getByRole("button", { name: "Open cart, 2 items" }).click();
  await expect(page.locator(".order-rail")).toHaveClass(/cart-open/);
  await page.getByRole("button", { name: "Close cart" }).click();
  await expect(page.locator(".order-rail")).not.toHaveClass(/cart-open/);
  await expect(page.getByRole("button", { name: "Open cart, 2 items" })).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("button", { name: "Open cart, 2 items" })).toBeFocused();
  await page.getByRole("button", { name: "Open cart, 2 items" }).click();
  await expect(page.locator(".order-rail")).toHaveClass(/cart-open/);
  await page.getByRole("button", { name: "Dismiss cart overlay" }).click({ position: { x: 10, y: 100 } });
  await expect(page.locator(".order-rail")).not.toHaveClass(/cart-open/);
  await page.getByRole("button", { name: "Open cart, 2 items" }).click();
  await expect(page.locator(".order-rail")).toHaveClass(/cart-open/);
  await page.getByRole("button", { name: /Review order/ }).click();
  await expect(page.getByRole("region", { name: "Order preview" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Yes, place my order/ })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
