export interface LegalSection { id: string; title: string; takeaway: string; paragraphs: string[]; bullets?: string[]; }
export interface LegalDoc { slug: string; title: string; intro: string; sections: LegalSection[]; }
export const LEGAL_META = {
  brand: "FalcTrust",
  operator: "FalcTrust",
  effective: "December 7, 2026",
  contact: "legal@falctrust.com",
  privacyContact: "privacy@falctrust.com",
  governing: "the Islamic Republic of Pakistan",
};
export const TERMS: LegalDoc = {
  slug: "terms", title: "Terms of Service",
  intro: "These Terms explain what FalcTrust does, what we promise, what we do not promise, and what we expect from you. Please read them once - they are written in plain language on purpose.",
  sections: [
    { id: "acceptance", title: "1. Acceptance of Terms", takeaway: "By creating an account or running a document check, you agree to these Terms. If you do not agree, please do not use FalcTrust.",
      paragraphs: [
        "FalcTrust is a trade-compliance service operated by FalcTrust (we, us, our). These Terms of Service, together with our Privacy Policy and Disclaimer, form a binding agreement between you and us.",
        "You accept these Terms by clicking any button that displays an agreement notice (for example Analyze Documents or Submit for Approval), by ticking the agreement checkbox during checkout or registration, or simply by using the service. Each of these actions is recorded as your electronic consent.",
        "You confirm that you are at least 18 years old and, if you use FalcTrust for a company, that you are authorised to bind that company to these Terms."
      ] },
    { id: "service", title: "2. Description of Service", takeaway: "FalcTrust compares the data inside your Invoice, Packing List and Bill of Lading and tells you where they disagree. It is a checking tool, not a bank, a carrier or a customs broker.",
      paragraphs: [
        "You upload up to three trade documents (Commercial Invoice, Packing List, Bill of Lading). Our servers read the text of those documents, extract the commercial fields, and compare them against each other using a rules engine built on international practice such as UCP 600, ISBP 821 and ISO 6346.",
        "The service returns a status (PASSED, REVIEW or FAILED), a risk score, a list of matched and mismatched fields, and a downloadable verification report that carries a SHA-256 fingerprint and a QR code so any third party can confirm the report is genuine.",
        "Certain compliance rules can be switched on or off per account from the Rules page. Rules marked Always-On (for example gross-weight matching, HS-code matching and date hierarchy) cannot be disabled, because they protect the integrity of every report we issue."
      ],
      bullets: [
        "We do not arrange shipping, insurance, banking or customs clearance.",
        "We do not issue, amend or guarantee any Letter of Credit.",
        "We do not act as your customs broker, freight forwarder or legal adviser."
      ] },
    { id: "disclaimer", title: "3. Disclaimer of Liability", takeaway: "FalcTrust only compares the data that appears in your documents. It is not legal, banking or customs advice, and it does not guarantee that a bank, carrier or customs authority will accept your shipment.",
      paragraphs: [
        "The service is provided as is and as available. Our engine can only detect differences between the documents you supply; it cannot detect facts that are absent from all of them, and it cannot verify that a document is genuine in the physical world.",
        "You remain fully responsible for every decision you take on the basis of a FalcTrust report, including whether to ship goods, present documents to a bank, or declare goods to customs. A PASSED result is not a warranty; a FAILED result is not a legal finding.",
        "To the maximum extent permitted by law, we are not liable for lost profits, delayed or seized shipments, bank discrepancy fees, customs penalties, or any indirect or consequential loss. Our total aggregate liability for any claim is limited to the fees you actually paid us in the twelve months before the claim."
      ] },
    { id: "responsibilities", title: "4. User Responsibilities", takeaway: "Upload only real documents that you have the right to use. Never use FalcTrust to create, test or polish forged paperwork.",
      paragraphs: [
        "You agree to upload only documents that are lawful, accurate to your knowledge, and yours or your client's to process. You must not use the service to design, validate or improve fraudulent documents, and you must not upload documents containing data you are not permitted to process.",
        "You are responsible for keeping your login credentials confidential and for all activity under your account. You must not probe, scan, reverse-engineer, resell or overload the service, and you must not attempt to access another user's data or rules.",
        "If you disable an optional compliance rule for your account, you accept that reports produced for you will not check that rule, and you bear the commercial consequences of that choice."
      ] },
    { id: "ip", title: "5. Intellectual Property", takeaway: "Everything that makes FalcTrust work - the name, logo, interface, code and checking logic - belongs to us. You receive a licence to use it, nothing more.",
      paragraphs: [
        "FalcTrust, its logo, user interface, rules registry, report layout and verification algorithm are the property of FalcTrust and are protected by copyright and trade-secret law. We grant you a personal, non-exclusive, non-transferable licence to use the service for your own trade-compliance purposes.",
        "You may not copy, scrape, white-label, rent or create derivative works from the service, and you may not remove any proprietary notice from a verification report. Reports you generate belong to you as documents, but the template, fingerprinting method and branding remain ours.",
        "References to UCP 600, ISBP 821, ISO 6346 and similar standards identify the rulesets our engine checks against; those standards remain the property of their respective publishers, and nothing here implies their endorsement of FalcTrust."
      ] },
    { id: "payments", title: "6. Payments & Refunds", takeaway: "Plans are paid in scan credits. Credits are activated only after we manually confirm your bank or mobile-wallet transfer. Unused paid credits never expire.",
      paragraphs: [
        "The free plan includes a one-time allowance of 50 scans per account. Paid plans add scan credits at the prices shown on the Billing page; prices are in US dollars and any local-currency figure is indicative only.",
        "Because we do not use a card processor, payment is made by direct transfer to our published bank or mobile-wallet account. You submit the transaction ID and a screenshot; an administrator verifies receipt and then activates your plan. Credits are added only after verification.",
        "Paid credits do not expire and are not reset monthly. Refunds are available within 7 days of activation only where the service materially failed to operate and your credits are unused. No refund is due for scans already consumed, for transfers made with an incorrect transaction ID, or where termination resulted from your breach of these Terms."
      ] },
    { id: "termination", title: "7. Suspension & Termination", takeaway: "We can suspend or close an account that breaks these Terms - immediately where the misuse is serious. You can leave at any time.",
      paragraphs: [
        "We may suspend or terminate your access, with or without prior notice, if we reasonably believe you have breached these Terms, uploaded fraudulent material, abused the service, or exposed other users or our infrastructure to risk.",
        "You may stop using FalcTrust and request account deletion at any time through our privacy contact. On termination your licence ends, but clauses on liability, intellectual property, governing law and data retention survive.",
        "Termination does not refund unused free allowance and does not remove our right to retain records we are legally required to keep."
      ] },
    { id: "law", title: "8. Governing Law & Disputes", takeaway: "Pakistani law governs these Terms. Before any court, both sides agree to try a good-faith resolution for 30 days.",
      paragraphs: [
        "These Terms are governed by the laws of the Islamic Republic of Pakistan, without regard to conflict-of-law rules. The courts of competent jurisdiction in Pakistan have exclusive authority over any dispute arising from the service.",
        "Before filing any claim, each party will give the other written notice and 30 days to resolve the dispute informally by contacting " + "legal@falctrust.com" + ". If a provision of these Terms is held unenforceable, the remainder continues in full force."
      ] },
    { id: "changes-terms", title: "9. Changes to These Terms", takeaway: "If we change these Terms we will say so clearly and give notice before material changes take effect.",
      paragraphs: [
        "We may update these Terms from time to time. The Last Updated date at the top of this page always reflects the current version. For material changes we will place a notice in the application or email you at least 14 days before they apply.",
        "Continuing to use FalcTrust after the effective date of a change means you accept the revised Terms."
      ] },
    { id: "contact-terms", title: "10. Contact", takeaway: "Questions about these Terms? Write to us - a human reads every message.",
      paragraphs: ["Contact FalcTrust at legal@falctrust.com for any question about these Terms, or privacy@falctrust.com for anything about your personal data."] },
  ],
};
export const PRIVACY: LegalDoc = {
  slug: "privacy", title: "Privacy Policy",
  intro: "This policy states exactly what FalcTrust collects, what it deliberately does not collect, where data lives, and the rights you hold over it. There are no hidden trackers and no sale of data.",
  sections: [
    { id: "collect", title: "1. Information We Collect", takeaway: "We collect your account details and a short, anonymised summary of each analysis. We do not keep your document files, your real invoice numbers or your exact invoice values.",
      paragraphs: [
        "Account data: the name, email address, company name, phone number and optional profile picture you provide, plus your plan and scan usage.",
        "Analysis metadata: for each check we store the invoice date, origin and destination country, HS code, loading and discharge ports, shipping line, incoterm, payment term, currency, a value band (for example tier_2_10k_50k), the document types compared, the categories of discrepancies found, the overall status, a risk score and a SHA-256 verification hash.",
        "What we deliberately do NOT store: the uploaded PDF or image files, the plaintext invoice number (only its SHA-256 hash), the exact invoice amount (only a value band), and buyer or seller names in clear text (the buyer name is stored only as a one-way hash)."
      ] },
    { id: "documents", title: "2. Document Security & Deletion", takeaway: "Your files are read in temporary server memory, analysed, and deleted immediately afterwards. Nothing is archived.",
      paragraphs: [
        "Uploaded documents are written to a temporary location on our server, parsed and compared, and then automatically deleted at the end of the same request. The verification report you download is generated on demand and is not persisted on our servers.",
        "Access to stored metadata is restricted per user at the database level: each account can read only its own rows, and administrative access requires a separate master credential held by the operator.",
        "Legacy note: analyses run before 7 December 2026 stored a copy of the generated report PDF in a private storage bucket. Those objects are not publicly accessible, and we will purge any of them on request."
      ] },
    { id: "use-ai", title: "3. How We Use Data & AI", takeaway: "Your metadata powers your own reports and, in aggregated anonymised form, helps us improve the rules engine. Your documents are never fed to any external AI service.",
      paragraphs: [
        "We use your data to run the checks you request, to render your dashboard and history, to let any holder of a report verify its authenticity via its hash, and to bill your account.",
        "Text extraction and rule evaluation run entirely on our own servers with our own deterministic engine. We do not transmit your documents or their contents to third-party AI providers, OCR vendors or translation services.",
        "In the future we may train internal models on aggregated, anonymised metadata (countries, ports, discrepancy categories, statuses). Such training never uses document files, plaintext invoice numbers, exact amounts or identifiable company names, and its output cannot be traced back to you."
      ] },
    { id: "third-parties", title: "4. Third-Party Services", takeaway: "Three infrastructure providers touch our systems: Supabase (database and login), Render (API hosting) and Vercel (website hosting). No advertisers, no data brokers, no payment processor.",
      paragraphs: [
        "Supabase stores the database and handles authentication. Render hosts our analysis API. Vercel hosts this website. Each acts as a data processor under its own published security commitments.",
        "Payments are verified manually against our bank or mobile-wallet statements; we never receive or store card numbers, and no payment gateway processes your data through FalcTrust.",
        "We do not embed advertising networks, cross-site trackers or third-party analytics scripts. We disclose data to authorities only where legally compelled."
      ] },
    { id: "rights", title: "5. Your Privacy Rights", takeaway: "You can see, correct, export or erase your data at any time, and close your account whenever you wish.",
      paragraphs: [
        "You may request a copy of the metadata we hold for your account, ask us to correct inaccuracies, or ask us to delete your account and associated records. We respond within 30 days after verifying your identity.",
        "You may withdraw any optional consent (for example profile picture storage) without affecting the core service, and you may object to anonymised aggregate use of your metadata by writing to us.",
        "To exercise any right, email privacy@falctrust.com from the address registered on your account."
      ] },
    { id: "cookies", title: "6. Cookies & Local Storage", takeaway: "Only strictly necessary storage is used: your login session and interface preferences. No advertising cookies.",
      paragraphs: ["We use a session token to keep you signed in and a small amount of browser storage for interface preferences such as your rule toggles. We set no marketing cookies, no fingerprinting scripts and no cross-site trackers." ] },
    { id: "retention", title: "7. Data Retention", takeaway: "Account data lives until you ask for deletion; analysis metadata is kept while your account is active and then anonymised.",
      paragraphs: [
        "Account and billing records are retained while your account is open. After closure or a deletion request, analysis metadata is either erased or irreversibly anonymised within 90 days, except where law requires longer retention.",
        "Security and audit logs are retained for 12 months and then deleted."
      ] },
    { id: "security", title: "8. Security Measures", takeaway: "Encryption in transit, row-level isolation in the database, hashed identifiers and server-only secret keys.",
      paragraphs: [
        "All traffic is encrypted with TLS. Database rows are isolated per user by row-level security policies; secret service keys exist only on our servers and are never shipped to the browser.",
        "Sensitive commercial identifiers are stored as one-way hashes or bands rather than plaintext, which limits the impact of any future incident. Administrative access to the platform is protected by a separate master credential and is limited to the operator."
      ] },
    { id: "children", title: "9. Children", takeaway: "FalcTrust is a business tool and is not directed at anyone under 18.",
      paragraphs: ["We do not knowingly collect data from children. If you believe a minor has created an account, contact us and we will delete it."] },
    { id: "transfers", title: "10. International Transfers", takeaway: "Our infrastructure providers may process data outside your country under their own safeguards.",
      paragraphs: ["Supabase, Render and Vercel operate data centres in multiple regions, including the European Union and the United States. We rely on their contractual and technical safeguards for any cross-border processing."] },
    { id: "changes-privacy", title: "11. Changes to This Policy", takeaway: "Material privacy changes are announced before they take effect.",
      paragraphs: ["We will update the Last Updated date above and, for material changes, notify you in the application or by email at least 14 days in advance. Continued use after that date constitutes acceptance."] },
    { id: "contact-privacy", title: "12. Contact", takeaway: "Our privacy mailbox is monitored by the operator directly.",
      paragraphs: ["Write to privacy@falctrust.com for any privacy request, or legal@falctrust.com for legal matters. Include your account email so we can verify you."] },
  ],
};
export const DISCLAIMER: LegalDoc = {
  slug: "disclaimer", title: "Disclaimer",
  intro: "A short, plain statement of what FalcTrust is and is not responsible for.",
  sections: [
    { id: "informational", title: "Informational Purpose Only", takeaway: "FalcTrust output is an automated comparison of document data, not professional advice.",
      paragraphs: [
        "Every status, score and message produced by FalcTrust is generated automatically by comparing the fields present in the documents you uploaded. It is provided for informational and internal-control purposes only.",
        "Nothing on this platform constitutes legal, financial, banking, insurance or customs advice, and no attorney-client or adviser-client relationship is created by your use of it."
      ] },
    { id: "no-warranty", title: "No Warranty of Acceptance", takeaway: "A PASSED report does not guarantee that a bank, carrier or customs authority will accept your documents.",
      paragraphs: [
        "Banks, carriers and customs administrations apply their own examination standards and may reach different conclusions from ours. Discrepancy fees, inspections, delays or refusals imposed by those parties are outside our control and outside our liability.",
        "Conversely, a FAILED or REVIEW status indicates only that our rules detected a difference or gap; it is not an allegation of fraud against any party."
      ] },
    { id: "user-duty", title: "Your Duty of Verification", takeaway: "You must independently verify any decision that carries commercial or legal risk.",
      paragraphs: ["Before shipping goods, presenting documents under a Letter of Credit, or making a customs declaration, verify the underlying facts with your bank, broker or adviser. FalcTrust is one control among many, not a substitute for professional judgement."] },
    { id: "standards", title: "Third-Party Standards", takeaway: "We reference international standards; their publishers own them and do not endorse us.",
      paragraphs: ["Mentions of UCP 600, ISBP 821, ISO 6346, US CBP and EU UCC materials identify the rulesets our engine implements. Those texts are the property of their publishers, and no publisher has certified or endorsed FalcTrust."] },
  ],
};
