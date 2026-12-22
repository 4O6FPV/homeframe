# Send the shopping list to a Kroger cart

Off until you set it up. Homeframe can put what's still on your shopping list into your own Kroger cart, at your store. You check out in Kroger's app or on its site: Homeframe never orders or pays.

It works with Kroger and the stores Kroger runs under other names (Ralphs, Fred Meyer, King Soopers, Smith's, Fry's, Harris Teeter and others), because they share one account.

> **Not tested against Kroger yet.** This was built from Kroger's public API documentation and tested against a stand-in for it. If something doesn't work with your account, [report a problem](report-a-problem.md).

## What you need

- A Kroger account (the one you shop with).
- A free Kroger developer app of your own. Homeframe can't ship one: each household brings its own.

## Set it up

1. Sign in at [developer.kroger.com](https://developer.kroger.com) with your Kroger account and create an application. Choose the **Production** environment, and give it the **Cart** and **Products** APIs.
2. In Homeframe, go to Settings → Connections → **Kroger cart** and check **Send the shopping list to a Kroger cart**. Homeframe shows a **Return address**. In your Kroger app, add that exact address as a redirect URI.
3. Copy the app's **Client ID** and **Client secret** into Homeframe and press **Save**. The secret is kept encrypted on the server and never shown again.
4. Press **Sign in to Kroger**. Kroger's page opens: sign in and allow access. You come back to Homeframe, signed in. If the page after signing in doesn't load (for example when you reach Homeframe through Home Assistant), copy that page's whole address and paste it under **Didn't come back here?**, then **Finish signing in**.
5. Under **Your store**, type your ZIP code, press **Find stores** and choose yours. Prices and what's in stock depend on the store.
6. Choose **Pickup** or **Delivery**.

## Send the list

1. Press **Match the shopping list**. Homeframe reads what's still to buy on the shopping list your meals go to (the same list **Share the list** reads) and looks up each item at your store.
2. Each item shows Kroger's closest products. Pick the right one, or **Skip this one**. An item Kroger doesn't have shows **Not found at your store**.
3. Press **Add to the Kroger cart**. The products go into your cart, and Homeframe remembers what you picked for each item, so next time it comes first.
4. Open Kroger's app or site to check the cart and check out.

Up to 60 items are matched at once. A longer list says how many are left: send these, then match again.

Nothing is sent to Kroger until you press **Match the shopping list**: then only the items' words (to search) and, when you add them, the chosen products.

## Instacart

Not offered. Instacart's developer platform is only for businesses that partner with Instacart, so there is nothing a household can sign up for. To shop the list on Instacart, use **Share the list** and paste it into Instacart's app.

## When something goes wrong

- **"Kroger refused the client ID or secret"**: copy both again from your Kroger app.
- **Kroger says the redirect URI doesn't match**: the **Return address** in Homeframe and the redirect URI in your Kroger app have to be exactly the same, including `http` or `https` and the port.
- **"Kroger signed Homeframe out"**: press **Sign in to Kroger** again. This happens when you change your Kroger password, remove the app's access, or don't use it for a long time.
- **Sign out of Kroger** forgets the sign-in on this server. Changing the client ID or secret signs out too.
