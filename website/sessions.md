---
title: One sign-in, several Inference Sessions
description: Choose which prepaid balance pays for a Taskwell and see how model rates affect what each credit buys.
---

# One sign-in, several Inference Sessions

Your **User Session** is your sign-in to Taskwell. It gives you access to your
workspace and history. You can stay signed in while choosing which prepaid
balance pays for each piece of work.

An **Inference Session** connects Taskwell to an inference provider through
Clear402. Each has a Session API Key, one credit identity and its own balance.
The key can access several models when they accept that credit. Switching
models within the same Inference Session draws on the same balance.

For example, you might use Inference Credits for Qwen3 Coder through OpenRouter,
then select an ImagineIF Inference Session for a poem using Qwen3 8B on Boumster.
Only compatible models appear for the selected key. Switching sessions leaves
the other balance in its original credit.

## Find your way around Taskwell

1. **My Credits** shows one total per credit identity. Expand **Balance details**
   to see each source and its reserved credits. To add funds, select **Add credits**,
   paste a Credit Key and choose **Review Credit Key**. Check the destination
   and amount, then choose **Create and fund balance** or **Confirm top-up**.
2. **My Wizards** shows the work those credits can fund. Pick a Wizard.
   Taskwell matches the balance for you. Use **Change credits** to switch.
   Describe what you want and select **Do a Taskwell**. Review the charge
   before you confirm.
3. **My Taskwells** keeps your results, versions and pending work together.
   Resume interrupted purchases here or use the saved request control in
   My Wizards. A retry uses the original funding source.

For example, Community Food Bank shares may appear in My Credits even when
no Wizard accepts them. Choose **Connect an existing Session API Key**
to connect a compatible shared balance. Refreshing Wizards is free.

## What happens if the connection times out?

For text answers, including questions with a picture or reviewed PDF excerpt,
Taskwell automatically checks once for a completed answer on the original
Prepaid Key. This check cannot run the model or charge you. It sends a request
identifier and a fingerprint instead of sending your question or image again.
If it finds the matching answer, Taskwell saves it in **My Taskwells** with
the original attachment and version history.

If the result is still unconfirmed, keep the original job and use **Resume saved
inference request**. A manual resume can finish a pending purchase. Starting
a new Taskwell would be a separate purchase. Image and vector generation keep
their existing recovery controls.

New chat results in **My Taskwells** show how each version arrived.

- **Completed normally** means the original request returned its answer.
- **Automatically recovered** means Taskwell verified and saved the answer from a free lookup.
- **Completed after resume** means you resumed the job manually.
- **Automatically recovered after resume** means the resumed request also needed a free lookup.

Older results keep their original labels. A successful lookup may include a random
reference stored in encrypted history to match the gateway event. It cannot
retrieve an answer or spend credits.

## What can I spend?

Two Session API Keys holding 2,300 and 3,100 Inference Credits give you
**5,400 available**. Each request draws from a single balance. If a Wizard
requires 5,000 credits on one key, you would need to top up one of those
keys before using it.

Taskwell checks the mint, unit and keyset before adding amounts together.
Reserved credits appear separately. A **partial total** includes only the
balances Taskwell could check. Choose **Refresh Wizards and balances** to
try again. Connecting a remembered key again in the same tab counts it once.

## Share a completed Taskwell

1. Sign in and open the version you want to share in **My Taskwells**.
2. Choose **Share Taskwell** and review the final result for private information.
3. Select **Create share link**, then **Copy link**. Send the link to your recipient.

Anyone with the link can view and copy that version without signing in.
They can read a formatted answer, open an interactive HTML preview in a
sandbox, or view a generated image until its original download deadline. Uploaded images saved with an answer appear above it. The page
excludes your instructions, drafts, other versions, account and payment details.
Check the answer itself for anything you want to keep private.

**Revoke share** stops future access through that link. It cannot recall
copies someone has already saved. Creating another link leaves the old one
revoked. Deleting the version or losing it from saved history also ends access.
A revision has its own link and stays private until you share it.

## Revise with another Wizard

Open the version you want in **My Taskwells** and choose **Continue
Taskwell**. Choose **Wizard and model** and review the matched credit. You can switch
between funded Inference Sessions, even for an older
fixed-price result or a balance that has since run out. Taskwell starts with the previous choice
when it can identify an eligible match. You can select a different model,
provider or funded session for each revision.

For example, draft a poem with Local Wizard using ImagineIF Credits. Then
choose Gemini Wizard and an Inference Credit balance to revise it. Check
the provider, rate and maximum charge before you approve. The selected
provider receives the original instructions if saved, the version you
opened and your requested changes. For a multi-step Taskwell, only its final
answer is shared along with the instructions. Only the selected balance pays
for the new answer. Each version keeps its own model, credit and usage details.

If a purchase is interrupted, resume it with the funding source that started
that revision. Reconnect the original temporary key if needed. A pending
purchase cannot switch sessions.

## What happened to my previous credits?

Signed-in Taskwells and revisions use Session API Keys. If you have an older
working balance, open **My Credits → Previous credits and history**. These
credits stay separate from the totals that Wizards can use. Taskwell leaves
them in the encrypted account journal until you collect them.

1. Check for unfinished payments. Resume an interrupted deposit or check
   an existing QR request. For pending work, use the saved request in
   **My Taskwells** or its cancellation option if offered.
2. Choose the previous balance and select **Cash out**. Redeem the token in
   OakGate and verify receipt before choosing **I redeemed this token**.
3. Repeat for each token. If interrupted, use **Show pending token** to
   retrieve the same token. Check your wallet before attempting redemption again.

To use the value again, issue a **fresh Credit Key** from the wallet and
review it under **Add credits**. Taskwell never moves old funds automatically.
**Test Drive** still uses the credits inside its own browser visit.

### Remember a shared balance

In **My Credits**, open **Connect an existing Session API Key**. Paste the
spending key, select **Remember this Session API Key** and choose **Connect balance**.
Taskwell saves the key encrypted for your account. When you sign back in,
Taskwell checks each saved balance and lists compatible Wizards automatically.
Expand **Balance details** in **My Credits** to see each key’s balance.
**Compatible Models** shows a count for that credit identity. Each model
counts once, even when several keys support it. Expand **Compatible Models (0)**
to see that no models are compatible yet. If discovery fails, the count
shows **unavailable** until you refresh.

Choose **View details** on a saved key for
Wizard and pricing information. These checks spend no credits.

Leave the box unchecked for a temporary connection that clears on reload
or disconnect. All apps using the same key share the balance. Keep your
own copy of the key and manage funding and withdrawals through Clear402.
Keep the Recovery Key private.

Choose **Forget key** to remove a saved key from Taskwell. The Clear402
session stays open and other apps can still use it. Finish or resume any
pending request first. Your completed Taskwells remain in your history.

[See how Taskwell matches three Credit Keys to two Inference Sessions](milestone-007.md).

## Can I fund a session before a model accepts my credits?

Yes. For example, paste a **ClearCare** Credit Key under **My Credits → Add credits**. Check the name,
amount and session limit before confirming. Taskwell checks Clear402’s funding catalogue and offers to create a session or top up
your existing ClearCare balance.

Look for ClearCare in **My Credits**. If no model accepts ClearCare
yet, you’ll see the balance without a Wizard for that credit. Refresh later to check for new models. To take your credits
back, choose **Manage balances and collect change → View balance**, then **Close balance and
collect change**. Your other Inference Sessions stay open.

Under **My Credits → Ready to collect**, choose **Collect Credit Key** for
the closed balance. Select **Copy Credit Key** and redeem it once in OakGate
or save it securely. **Hide key** hides it without removing the recovery copy.
If you reload or sign back in, you can retrieve the same key again.

Once you have saved or redeemed the key, tick the confirmation box and select
**Confirm collection**. This permanently removes Taskwell’s recovery copy.
If you already redeemed the key, skip the import and confirm collection.

## How much work does a credit buy?

A provider can set three rates for each model and accepted credit. **Uncached
input** covers new prompt content, **cached input** covers tokens the provider
reports as reused, and **output** covers tokens the model generates. Each rate
is quoted in credits per million tokens. A lower cached rate can make repeated
context cheaper. A lower output rate makes longer answers cheaper.

In our Boumster example, the same Qwen3 8B model had free input in both
categories. For an answer with 2,000 output tokens, the two offers worked out
as follows.

| Credit | Credits per million output tokens | Charge for the answer |
| --- | ---: | ---: |
| Inference Credits | 500,000 | 1,000 |
| ImagineIF Credits | 5,000 | 10 |

One ImagineIF Credit bought **100 times as much output** under these offers.
That comparison tells you how much work each credit buys on this model.
It does not establish a 100-to-1 exchange rate between the credits.

### How the market feeds back into rates

The provider sets the purchasing power it offers. Buyers and sellers determine
what they are willing to pay for a credit. A more attractive offer can increase
demand for that credit, alongside factors such as supply and how many other
providers accept it.

If buyers pay more for a credit, the same answer can become more expensive
even when its credit charge stays constant. A provider could respond by
lowering the output rate, or discounting cached input to attract repeat work.
Those revised offers can influence demand again. This is a possible market
response. Taskwell displays provider terms and does no currency conversion.

[Explore which models each balance can fund](milestone-008.md).

## Create a vector design

Choose **Graphic Design Wizard · Recraft V4** in **My Wizards**. A single
eligible Inference Session needs at least **1,000 available Inference Credits**
to cover the maximum charge. Taskwell checks this separately from the
5,000-credit Image Wizard. After a top-up, select **Refresh Wizards and balances**.

Describe a design in up to 1,500 characters. For example, try this prompt.

> Design a square emblem for a lakeside canoe club. Use a red canoe, dark
> pines and a golden sun. Use simple shapes, flat colours and no text.

Review the selected balance and price before approving one design. Clear402
sends the description to Recraft V4 through Cheaper Inference. It counts
the complete SVG text, including metadata, with the Qwen3 tokenizer.
At the pilot rate, 10 SVG tokens cost one credit. Clear402 rounds up once
and caps the charge at 1,000 credits. The prompt is free. For example,
5,721 SVG tokens cost **573 credits**. The rest stays in your session.

In **My Taskwells**, check the preview, token count and charge. Choose
**Download SVG** within 24 hours to keep the original, scalable file.
Share links observe the same deadline. **Continue Taskwell** creates a
new purchase from the revised description and keeps the previous version.
If the purchase is pending, choose **Resume saved inference request** with
the original session to recover it before ordering another design.

## Create an image

In **My Wizards**, choose **Image Wizard**. It appears when Clear402
offers GPT Image 2 for your session and the available balance is between
5,000 Inference Credits and the provider's tender limit. If you just topped
up, select **Refresh Wizards and balances**.

Describe one image in up to 1,500 characters. For example, try “A neighbourhood
barbecue poster with hand-drawn vegetables and room for a date at the top.”
Review the selected balance and confirm the offer. A fixed image costs
**5,000 Inference Credits**. A metered offer displays its output rate and
a maximum of **5,000 Inference Credits**. For example, at 25 credits per
output token, 99 free input tokens and 196 output tokens cost **4,900 credits**.
A balance of 12,000 then has 7,100 left. Taskwell checks the charge against
the original rate and shows the token counts on the receipt. Clear402
sends your description to GPT Image 2 through OpenRouter. One purchase produces
one 1,024 × 1,024 PNG at the low quality setting.

Open **My Taskwells** to preview the image, see the charge and remaining
balance at purchase, and choose **Download PNG** or **Download PDF** within 24 hours. For a vector design, select **Print / Save as PDF** and choose the PDF destination in your browser. The download also
ends if you delete the version or it leaves history. Keep a local copy.
**Continue Taskwell** lets you edit the description and approve a new
image at the current offer. Only the revised text goes to the model, so the composition
can change.

If the result is unconfirmed, use **Resume saved inference request** with
the same Inference Session. Taskwell reuses the original purchase ID.
After the download expires, the receipt stays with the saved version.

## What happens when you leave?

| Action | What happens |
| --- | --- |
| Disconnect | Clears a temporary key from this tab. Reloading also disconnects it. |
| Hide details | Hides the selected balance. Its Wizards remain available. |
| Forget key | Removes a remembered key from your account and leaves its Inference Session open. |
| Sign out | Ends your Taskwell User Session. Managed Inference Sessions remain available when you sign back in. Submitted work can still finish. |
| Close balance and collect change | Permanently closes only the selected managed Inference Session and returns any remaining credits as a Credit Key. |

If interrupted, use **Resume funding**, **Resume top-up**, **Resume closure**
or **Resume saved inference request** for the original operation. You can
retrieve the same returned Credit Key until you confirm collection. Import it
once into your wallet and verify receipt before selecting **I have collected
my change**.

## Try the Health and Wellness Wizard

With a funded **ClearCare** balance, choose **Health and Wellness Wizard · Muse Spark 1.3** in My Wizards. Ask a general wellness question or attach one synthetic chart. For example, try this prompt with a sample step-count chart.

> Which days have the most and fewest steps? Describe the pattern in two sentences and suggest one simple way to build a walking habit.

Attach **one PNG, JPEG or PDF** to a new request or revision. Use synthetic examples only.

For a PDF, Taskwell extracts text in your browser. The original file and filename stay on your device. Choose an unlocked sample up to 10 MiB and 12 pages.

1. Enter a question, such as “Explain the labels and units on this fictional lab report in plain language.”
2. Check the extracted text against the original. Verify decimals, units and table columns. Edit it or highlight a passage and choose **Keep selected text only**. You can send up to 8,000 characters.
3. For a scan or chart, select one page as an image instead. Check the preview carefully. Edits to the text do not hide anything in the picture.
4. Confirm the review and choose **Do a Taskwell**. Confirm the price. Muse Spark receives your question with the edited text or one page image in a single request.

The excerpt stays encrypted during pending work and recovery. Taskwell does not add it separately to the completed report. The answer may repeat it. A selected page image follows the same storage and sharing rules as an uploaded picture.

For a static PNG or JPEG, choose the image directly. Your browser automatically fits a copy within 1,024 × 1,024 pixels and 2 MiB before upload. It preserves proportions and may compress the copy as a JPEG or reduce its dimensions further. Your original stays unchanged. The pilot sends your question and any image, including metadata, through Clear402 to Cheaper Inference and its provider. Clear402 requests zero data retention for Muse Spark. Use synthetic data only. Leave out personal health information. The Wizard is for general education and has not been evaluated for clinical use.

At 5,000 ClearCare credits per million output tokens, a 300-token completion including reasoning costs two credits. Text and image input are free. Each answer rounds up separately. An 8,192-token answer costs 41 credits at most. The earlier 4,096-token offer has a 21-credit maximum. A smaller available balance reduces the output allowance.

Taskwell keeps the attachment in the encrypted pending request for recovery. When the answer is ready, Taskwell stores an encrypted copy without file metadata for sharing and PDF downloads. When you delete this version of your Taskwell or it leaves history, Taskwell deletes its stored image and disables its share link. Revoking the link alone keeps the image in your history. People can keep copies they already downloaded. **Download PDF** includes the image above the answer. Review both before choosing **Share image and answer**. Anyone with the link can copy both. **Continue Taskwell** sends the earlier text. Attach the image again if the next answer needs it.
