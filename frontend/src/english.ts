// Ekranın İngilizcesi ve sunucunun Türkçe yazdığı hazır cümlelerin karşılıkları.

import type { Access, BotDocument, Listing } from "./api";
import type { turkish } from "./turkish";

type Seen = Access & { shared_with: number };

const counted = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

function viewers({ visibility, department, shared_with: shared }: Seen): string {
  if (visibility === "company") return "everyone in the company";
  const own = visibility === "department" ? `the ${department} department` : shared ? "you" : "only you";
  return shared ? `${own} and ${counted(shared, "person", "people")} you shared it with` : own;
}

const moment = new Intl.DateTimeFormat("en-GB", { dateStyle: "short", timeStyle: "short" });
const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

function midnight(date: Date): number {
  return new Date(date).setHours(0, 0, 0, 0);
}

export const english: typeof turkish = {
  language: "en",
  otherLanguage: { code: "tr", name: "Türkçe" },
  platform: "Bot platform",
  notOpened: "The screen could not be opened. Reload the page.",
  close: "Close",
  cancel: "Cancel",
  notDone: "That did not work. Try again.",
  optional: "(optional)",
  delete: "Delete",
  remove: "Remove",
  back: "Back",
  documents: "Documents",
  botClosed: "This bot does not exist or is not open to you.",

  bots: "Bots",
  somethingNew: "Something new",
  newBot: "New bot",
  homeScreen: "Home",
  pinnedBots: "Pinned",
  otherBots: "Other bots",
  sharedWithYou: "Shared with you",
  justArrived: "Just arrived",
  marketplace: "Marketplace",
  waiting: (count) => `${counted(count, "suggestion")} waiting for approval`,
  testUser: "Test user",

  whatDoYouNeed: "What do you need to know?",
  noBots: "No bot is open to you",
  buildBot: "Build a new bot",
  noUsers: "There are no users yet",
  loadExamples: "To load the examples:",
  lookingForBot: "Looking for the right bot…",
  severalFit: (count) => `${count === 2 ? "Two" : "Three"} bots have documents about this. Which one should I ask?`,
  noneFits: "I could not find a bot that fits this question. Which one should I ask?",
  searchFailed: "I could not look for the right bot. Which one should I ask?",
  whichBot: "Which bot should I ask?",
  noDocuments: "No documents, general knowledge",
  noVisibleDocument: "No documents you can see",
  documentCount: (count) => counted(count, "document"),
  companyBot: "Company bot",
  sharedBy: (name) => `Shared by ${name}`,

  copyBot: "Take a copy",
  copyHint: "A copy you can change as you like",
  share: "Share",
  editBot: "Edit bot",
  pin: "Pin",
  unpin: "Unpin",
  pinBot: (name) => `Pin ${name}`,
  forget: "Delete chat",
  forgetTitle: "Delete this chat?",
  forgetText: "It is kept only in this browser and cannot be brought back.",

  yourQuestion: "Write your question",
  yourReply: "Write your reply",
  send: "Send",
  stop: "Stop",
  stopped: "Stopped",
  testModel: "There is no model key. Answers are for testing and do not come from AI.",
  thinking: "Preparing the answer",
  answering: (name) => `${name} answers this question`,
  askAnother: "Ask another bot",
  noAnswer: "No answer came. Try asking again.",
  understood: (question) => `I understood: ${question}`,
  unconfirmed: "Not confirmed, check it in the source",
  fromPicture: "Read from a picture",
  generalKnowledge: "General knowledge, not based on a document",
  withheld: "The original of this bot has documents you may not see, the answer could be in them",
  absentCodes: (codes) => `${codes} from your question is not in this source, check it`,
  nearest: "Closest places to your question",
  sources: "Sources",
  moreDocuments: (count) => `${count} more ${count === 1 ? "document" : "documents"}`,

  sourceDocument: "Source document",
  sourceNotOpened: "The document could not be opened",
  previousPlace: "Previous place",
  nextPlace: "Next place",
  readText: "Text that was read",
  closeSource: "Close document",
  zoom: "Enlarge the page picture",
  row: "Row",

  photo: "Photo",
  addPhoto: "Add the writing in a photo",
  photoNeedsKey: "Photos need a model key",
  takePhoto: "Take a photo",
  choosePhoto: "Choose from gallery",
  readingPhoto: "Reading the photo…",
  noWriting: "I could not find readable writing in the photo.",
  writingCut: "The writing did not fit, its end is missing. Delete what you do not need.",
  checkWriting: "Compare the writing with the photo, add your question and send.",
  notAPhoto: "This file could not be opened as a photo.",
  photoFailed: "The photo could not be read.",

  dictate: "Dictate",
  voiceNeedsKey: "Voice needs a model key",
  converse: "Talk",
  converseHint: "Ask by speaking, listen to the answer",
  notHeard: "I did not catch that, try again.",
  notTranscribed: "The recording could not be turned into text.",
  noMicrophone: "The microphone was not allowed.",
  recordingFailed: "The recording could not start.",
  conversation: "Voice conversation",
  endConversation: "End the voice conversation",
  backToWriting: "Back to writing",
  openingMicrophone: "Opening the microphone",
  listening: "Listening",
  sayAgain: "I did not catch that, say it again",
  sendSpeech: "Done, send",
  looking: "Looking",
  touchToStop: "Touch to stop",
  readAloud: "Read aloud",
  stopReading: "Stop reading",
  goodbye: /^(ok|okay|thanks|thank you)?\s*(close|stop|goodbye|bye|see you)$/,
  voiceFailed: "The voice service could not be reached.",
  noAnswerSpoken: "No answer came.",

  askBot: "Ask a question",
  submit: "Put in Marketplace",
  submitAgain: "Suggest again",
  copyIsYours: "This copy is yours, change it as you like.",
  rejected: (reason) => `Marketplace: not accepted. ${reason}`,
  isListed: "listed",
  isWaiting: "waiting for approval",
  botName: "Name",
  icon: "Icon",
  whatIsItFor: "What is it for?",
  instructions: "Instructions",
  instructionsExample: "Answer questions from people on the sewing line in short, plain sentences.",
  oldInstructions: "Earlier versions",
  until: (date) => `Until ${moment.format(new Date(date))}`,
  bringBack: "Bring back to the box",
  glossary: "Glossary",
  term: "Term",
  equivalent: "Word used in the document",
  termExample: "Term, for example paça",
  equivalentExample: "Word used in the document, for example leg opening",
  whoUsesIt: "Who will use the bot?",
  onlyMe: "Only me",
  asCompanyBot: "Company bot, only admins edit it",
  companyBotUsers: "Who will use the company bot",
  everyone: "Everyone in the company",
  build: "Build bot",
  save: "Save",
  saved: "Saved",
  documentsLater: "You add documents in the next step.",
  deleteBot: "Delete bot",
  deleteTitle: (name) => `Delete ${name}?`,
  deleteCompanyBot: "This is a company bot, it is deleted for everyone who uses it.",
  deleteBotText: "Documents stay in the library and copies others took stay with them. This cannot be undone.",

  viewers,
  ready: "Ready",
  seenBy: (document: BotDocument) => `Seen by: ${viewers(document)}`,
  nothingRead: "No writing could be read. The bot cannot answer from this document.",
  inQueue: "In the queue",
  reading: "Reading…",
  notRead: (reason) => `Could not be read. ${reason}`,
  removeUpload: (name) => `Remove ${name}`,
  youCanLeave: "You can leave this page, reading goes on.",
  closeToAll: "Close to everyone",
  closeToAllTitle: (title) => `Keep ${title} only for you?`,
  closeToAllText: "Everyone who can see it now loses access, and their bots can no longer answer from it.",
  deleteDocument: "Delete document",
  deleteDocumentText: (bots) =>
    `${bots > 1 ? `It is also deleted from the ${bots} bots that use it.` : "The bot can no longer answer from it."} This cannot be undone.`,
  detach: "Take out of bot",
  detachDocument: (title) => `Take ${title} out of the bot`,
  noneYouCanSee: "This bot has no documents you can see. It does not answer from general knowledge.",
  answersGenerally: "A bot without documents answers from general knowledge.",
  uploadFile: "Upload files",
  files: "Files",
  uploadHint: (slides) =>
    `PDF, Word, Excel${slides ? ", PowerPoint" : ""}, picture or text file. It replaces a file with the same name that you uploaded to this bot.`,
  companyViewers: (department) =>
    `Will be seen by: ${department ? `the ${department} department` : "everyone in the company"}`,
  whoSeesFiles: "Who may see these files?",
  departmentOf: (name) => `${name} department`,
  upload: "Upload",
  sending: "Sending…",
  fromLibrary: "Add from the library",
  findDocument: "Find a document",
  noDocumentFound: "No document found.",
  selectAll: "Select all",
  addDocuments: (count) =>
    count > 0 ? `Add ${count} ${count === 1 ? "document" : "documents"}` : "Add the selected ones",

  backToBot: "Back to the bot",
  onlyOwnerShares: "Only the owner can share a bot.",
  shareWithWhom: "Share with whom?",
  choosePerson: "Choose a person",
  nobodyToShare: "There is nobody else to share with.",
  sharedWith: (bot, person) => `${bot} was shared with ${person}.`,
  sureToShare: (bot, person) => `Share ${bot} with ${person}?`,
  shareText: (person) => `${person} gets their own copy. This cannot be undone.`,
  documentsToo: "Send the documents too?",
  yesTheseDocuments: "Yes, let them see these documents:",
  willOpen: (document, person) => `Now seen by: ${viewers(document)}. Sharing also opens it to ${person}.`,
  onlyInstructions: "No, send only the instructions",
  stayingDocuments: (titles) => `Not sent because they are not yours: ${titles}`,

  onlyOwnerSubmits: "Only the owner can suggest a bot.",
  sureToSubmit: (bot) => `Put ${bot} in Marketplace?`,
  submitText:
    "An admin reviews the bot and the documents you send. Once approved, everyone sees the bot and can take a copy.",
  whatIsThisFor: "What is this bot for?",
  yesToAllowed: "Yes, to people allowed to see them. Others are only told how many are left out",
  goesToNobody: ", goes to nobody",
  sendForApproval: "Send for approval",

  findBot: "Find a bot",
  noBotFound: "No bot found.",
  backToMarket: "Back to Marketplace",
  listedBy: (person: string, state: Listing["state"]) =>
    ({ listed: "Added by ", waiting: "Waiting for approval, ", rejected: "Not accepted, " })[state] + person,
  addYourOwn: "It has no documents you can see, you can add your own.",
  answersWithoutDocuments: "It has no documents and answers from general knowledge.",
  documentsWithheld: (count) =>
    `Your copy comes without ${count === 1 ? "1 document" : `${count} documents`} you may not see. You can add your own.`,
  removeTitle: (name) => `Remove ${name}?`,
  removeText: "Nobody can take a copy any more. Copies already taken and the original bot stay.",

  waitingTitle: "Waiting for approval",
  onlyAdminApproves: "Only an admin can see what waits for approval.",
  nothingWaits: "No suggestion is waiting.",
  daysAgo: (date) => relative.format(Math.round((midnight(new Date(date)) - midnight(new Date())) / 86_400_000), "day"),
  examine: "Review",
  examineBot: (name) => `Review the suggestion ${name}`,
  allowed: ({ visibility, department }) =>
    visibility === "private"
      ? "only people who were given access"
      : viewers({ visibility, department, shared_with: 0 }),
  approve: "Approve",
  reject: "Reject",
  whyReject: (name) => `Why is ${name} rejected?`,
  reason: "Reason",
};

// {} yerine gelen ad ya da sayı olduğu gibi geçer. Dar kalıp geniş olandan önce durur.
// Sunucudaki cümle değişirse english.test.ts burayı da değiştirmeyi hatırlatır.
export const serverSentences: Record<string, string> = {
  "Belgelerde bulamadım.": "I could not find this in the documents.",
  "Soruyu anlayamadım. Başka türlü yazıp yeniden sorar mısın?":
    "I did not understand the question. Could you put it another way?",
  "Bana şu belgelerle ilgili soru sorabilirsin:": "You can ask me about these documents:",
  "sayfa {}": "page {}",
  "başlıksız metin": "text without a heading",
  "{} sayfası, satır {}": "sheet {}, row {}",
  "Bu bir deneme cevabı. Gerçek model bağlanınca burada genel bilgiyle cevap yazacak.":
    "This is a test answer. Once a real model is connected, it answers here from general knowledge.",
  "Hangi belgeye göre: {}?": "According to which document: {}?",

  "Şunu anladım: {}": "I understood: {}",
  "Değer ekranda gösteriliyor.": "The value is shown on the screen.",
  "Sorum ekranda, cevabını söyleyebilirsin.": "My question is on the screen, you can say your reply.",
  "Sorduğun kod bu kaynakta yazmıyor, ekrandan kontrol et.":
    "The code you asked about is not in this source, check it on the screen.",
  "Bu genel bilgi, belgeye dayanmıyor.": "This is general knowledge, not based on a document.",

  "İnternet bağlantısı yok. Bağlanınca yeniden sor.": "There is no internet connection. Ask again once you are online.",
  "Model servisi cevap vermiyor. Biraz sonra yeniden dene.": "The model service does not answer. Try again in a while.",
  "Cevap alınamadı. Yeniden sormayı dene.": "No answer came. Try asking again.",

  "Bu bot yok ya da sana açık değil.": "This bot does not exist or is not open to you.",
  "Bu belge yok ya da sana açık değil.": "This document does not exist or is not open to you.",
  "Ad ve talimat boş olamaz.": "Name and instructions cannot be empty.",
  "Sözlükte terimin ve karşılığının ikisi de yazılmalı.": "In the glossary, fill in both the term and its equivalent.",
  "Bu botu yalnız sahibi, şirket botunu yönetici düzenleyebilir.":
    "Only the owner can edit this bot, and only an admin a company bot.",
  "Belge kendi botuna, yöneticiysen şirket botuna eklenebilir.":
    "You can add a document to your own bot, or to a company bot if you are an admin.",
  "Belgeyi yalnız sahibi kapatabilir.": "Only the owner can close a document.",
  "Belgeyi yalnız sahibi, şirket belgesini yönetici silebilir.":
    "Only the owner can delete a document, and only an admin a company document.",
  "Bot kendinle paylaşılamaz.": "You cannot share a bot with yourself.",
  "Bir botu yalnız sahibi paylaşabilir.": "Only the owner can share a bot.",
  "Böyle bir kişi yok.": "There is no such person.",
  "Böyle bir departman yok.": "There is no such department.",
  "Açıklama 1 ile {} harf arasında olmalı.": "The description must be 1 to {} letters long.",
  "Bir botu marketplace'e yalnız sahibi koyabilir.": "Only the owner can put a bot in Marketplace.",
  "Neden geri çevrildiğini yaz.": "Write why it is rejected.",
  "Bu ilan yok ya da kaldırılmış.": "This listing does not exist or was removed.",
  "İlanı yalnız sahibi ya da yönetici kaldırabilir.": "Only the owner or an admin can remove a listing.",
  "Bunu yalnız yönetici yapabilir.": "Only an admin can do this.",
  "Bu öneri artık beklemiyor: geri alınmış, yenilenmiş ya da sonuçlanmış.":
    "This suggestion is no longer waiting: it was withdrawn, renewed or already decided.",

  "Departmanın yazılı değil, belge departmana açılamaz.":
    "Your department is not recorded, so the document cannot be opened to it.",
  "Dosya adı boş ya da çok uzun: {}": "The file name is empty or too long: {}",
  "Bu dosya türü yüklenemiyor: {}": "This kind of file cannot be uploaded: {}",
  "Bu dosya yok, senin değil ya da şu an okunuyor.":
    "This file does not exist, is not yours or is being read right now.",
  "Okunurken program kapandı. Yeniden yükle.": "The program closed while reading it. Upload it again.",
  "Beklenmeyen bir hata oldu, dosya okunamadı.": "Something unexpected happened and the file could not be read.",
  "Dosya bozuk ya da şifreli, açılamadı: {}": "The file is damaged or has a password and could not be opened: {}",
  "Bu bir metin dosyası değil.": "This is not a text file.",
  "Belge boş: {}": "The document is empty: {}",
  "Yeni okuma boş çıktı, eskisi korundu: {}": "The new reading came out empty, the old one was kept: {}",
  "Belge okuyucu (Tika) cevap vermiyor, biraz sonra yeniden dene.":
    "The document reader (Tika) does not answer, try again in a while.",
  "Belge okuyucu (Tika) açılamadı.": "The document reader (Tika) could not be started.",
  "Belge okuyucu (Tika) sayfa resmini modele sormadı.":
    "The document reader (Tika) did not show the page picture to the model.",
  "Belge okuyucu (Tika) bu bilgisayarda çalışmıyor: {}": "The document reader (Tika) does not run on this computer: {}",
  "Belge okuyucu (Tika) indirilemedi, internete bağlanıp dene.":
    "The document reader (Tika) could not be downloaded, connect to the internet and try again.",
  "İndirilen belge okuyucu (Tika) beklenen dosya değil, kullanılmadı.":
    "The downloaded document reader (Tika) is not the expected file and was not used.",
  "Resim ya da tablo var, tam okunamadı: sayfa {}": "It has a picture or table and was not read fully: page {}",
  "{} resim okunamadı.": "Pictures not read: {}.",
  "{} resim ya da gömülü dosya okunamadı.": "Pictures or embedded files not read: {}.",

  Şirket: "Company",
  "{} paylaştı": "Shared by {}",
  "Yalnız sen": "Only you",
  Damla: "Drop",
  Çakıl: "Pebble",
  Yaprak: "Leaf",
  Kemer: "Arch",
  Bulut: "Cloud",
  Elmas: "Diamond",
  Yonca: "Clover",
  Tepe: "Hill",
};
