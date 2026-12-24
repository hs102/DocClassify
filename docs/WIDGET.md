# Upload widget: design

Status: built. See the Upload widget section of the README to try it.

The widget tells people they chose the wrong document while they are still on the upload page. It is added to a file field the business already has. Their form keeps working as before, with or without us.

## Adding it

On the page:

```html
<script src="https://docclassify.example/widget.js" defer></script>
<input type="file" name="payslip" data-docclassify="salary_slip" data-token-url="/docclassify-token">
```

On their server, one small route at `/docclassify-token`. It checks that the person is signed in, calls our `POST /v1/widget-tokens` with the API key, and returns the token.

The route is needed because anything in a page can be copied. With the API key in the page, a stranger could use up the business's checks. A token is safe to hand out: it lasts 15 minutes, works for one document type and one website address, and allows 10 checks.

## What the person sees

| Result | Message | Can they continue? |
|---|---|---|
| Checking | "Checking your document" | Yes, they never have to wait |
| Match | "Looks right" | Yes |
| Needs review | Nothing that sounds like an error: "Added" | Yes |
| No match | The reason, with "Choose another file" and "Use it anyway" | Yes, after choosing |
| Our service fails or is slow (10 seconds) | Nothing | Yes |

In shadow mode the person sees nothing at all.

## What the business gets

- A `docclassify:result` event on the field, for their own scripts.
- The check's id in a hidden form field, and `GET /v1/checks/{id}` for their server to read the verdict and whether the person chose "Use it anyway". The page itself can be tampered with, so their server should not trust it.
- One colour (`data-color`), light or dark, and their own wording for each message. Their page's styles cannot break the widget, and ours cannot leak into their page.

## What it cannot promise

- The check's id proves that a file was checked, not that it is the file the person sent in the end. Someone determined can check a good file and submit another. A business that needs certainty also sends the final file to `POST /v1/checks` from its server.
- Only browsers respect the website address in a token. A stolen token works elsewhere until it runs out, which is why it is small and short-lived.
- The token route must only answer signed-in people. Otherwise anyone can fetch tokens and use up the monthly checks.

## Limits, so that visitors cannot hold up the business's own servers

At most 5 of an organisation's 8 checks at once can come from the widget, and a file takes its place only once it has arrived. While files arrive, 20 per organisation and 2 per token are allowed. Each API key can have 10,000 unexpired tokens. Past any of these, the widget shows nothing and the upload goes through.

## Rules it must keep

- A failure on our side never stops an upload.
- Works with a keyboard and a screen reader, and on phones.
- The file goes straight from the browser to us, is checked and is not kept. Their privacy notice has to mention that.
- Widget checks count towards the monthly limit and appear as their own source on the usage page.

## Not in the first version

Blocking uploads, several files in one field, other languages built in, and ready-made React or Vue packages.
