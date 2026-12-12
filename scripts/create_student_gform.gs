/**
 * PlaceMind Google Form Generator (Google Apps Script)
 *
 * Creates a Google Form for collecting student placement records matching PlaceMind's Excel importer:
 *   - Full Name
 *   - Institutional Email
 *   - Date of Birth
 *   - ID Card Number (primary key & main student login password)
 *   - USN (optional if same as ID Card Number)
 *   - Batch (dynamically populated from PlaceMind Admin Batch Management via /api/public/batches)
 *   - Branch
 *   - Semester, CGPA, Active Backlogs, Total Backlogs, Phone Number
 *
 * Instructions:
 * 1. Open https://script.google.com -> New Project.
 * 2. Paste this file (or download the pre-filled script directly from PlaceMind Admin -> Student Management -> Generate Google Form).
 * 3. Set PLACEMIND_BASE_URL to your deployed PlaceMind URL (e.g. https://placemind.onrender.com).
 * 4. Run createPlaceMindStudentForm() and export responses from the linked Google Sheet as .xlsx.
 */

const PLACEMIND_BASE_URL = "http://127.0.0.1:5000";
const BRANCH_OPTIONS = ["CSE", "ISE", "AIML", "ECE", "EEE", "MECH", "CIVIL", "AIDS", "CSBS"];

function fetchBatchesFromPlaceMind_() {
  const url = PLACEMIND_BASE_URL.replace(/\/+$/, "") + "/api/public/batches";
  const resp = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  if (resp.getResponseCode() !== 200) {
    throw new Error("Unable to fetch batches from " + url + " (HTTP " + resp.getResponseCode() + ")");
  }
  const data = JSON.parse(resp.getContentText());
  const batches = (data.batches || []).map(function (b) { return b.name; });
  if (!batches.length) {
    throw new Error("No active batches found. Create batches in PlaceMind Admin -> Batch Management first.");
  }
  return batches;
}

function createPlaceMindStudentForm() {
  const batchChoices = fetchBatchesFromPlaceMind_();
  const form = FormApp.create("PlaceMind — Student Placement Registration");
  form.setDescription(
    "Submit your academic details for PlaceMind Campus Placement Portal. " +
    "Your Institutional Email, Date of Birth, and ID Card Number will be used to sign in."
  );
  form.setCollectEmail(false);
  form.setAllowResponseEdits(false);

  form.addTextItem().setTitle("Full Name").setRequired(true);

  const emailItem = form.addTextItem().setTitle("Institutional Email").setRequired(true);
  emailItem.setValidation(FormApp.createTextValidation().requireTextIsEmail().build());

  form.addDateItem().setTitle("Date of Birth").setRequired(true);

  form.addTextItem()
    .setTitle("ID Card Number")
    .setHelpText("Primary institutional ID card number (also your main PlaceMind portal password).")
    .setRequired(true);

  form.addTextItem().setTitle("USN").setRequired(false);

  const batchItem = form.addListItem().setTitle("Batch").setRequired(true);
  batchItem.setChoiceValues(batchChoices);

  const branchItem = form.addListItem().setTitle("Branch").setRequired(true);
  branchItem.setChoiceValues(BRANCH_OPTIONS);

  const semItem = form.addTextItem().setTitle("Semester").setRequired(false);
  semItem.setValidation(FormApp.createTextValidation().requireNumberBetween(1, 12).build());

  const cgpaItem = form.addTextItem().setTitle("CGPA").setRequired(true);
  cgpaItem.setValidation(FormApp.createTextValidation().requireNumberBetween(0, 10).build());

  const activeBl = form.addTextItem().setTitle("Active Backlogs").setRequired(true);
  activeBl.setValidation(FormApp.createTextValidation().requireWholeNumber().build());

  const totalBl = form.addTextItem().setTitle("Total Backlogs").setRequired(false);
  totalBl.setValidation(FormApp.createTextValidation().requireWholeNumber().build());

  form.addTextItem().setTitle("Phone Number").setRequired(false);

  const sheet = SpreadsheetApp.create("PlaceMind Student Responses");
  form.setDestination(FormApp.DestinationType.SPREADSHEET, sheet.getId());

  Logger.log("Form URL: " + form.getPublishedUrl());
  Logger.log("Linked Sheet URL: " + sheet.getUrl());
  return {
    formUrl: form.getPublishedUrl(),
    sheetUrl: sheet.getUrl(),
    batches: batchChoices
  };
}
