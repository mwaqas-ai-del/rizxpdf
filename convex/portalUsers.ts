import { mutation, query } from "./_generated/server";
import { v } from "convex/values";
import { requireServiceSecret } from "./auth";

function publicUser(record: {
  _id: string;
  email: string;
  fullName: string;
  company: string;
  purpose: string;
  role: "admin" | "user";
  status: "pending" | "approved" | "rejected";
  createdAt: string;
  approvedAt: string | null;
  rejectedAt: string | null;
  lastLoginAt: string | null;
}) {
  return {
    id: record._id,
    email: record.email,
    full_name: record.fullName,
    company: record.company,
    purpose: record.purpose,
    role: record.role,
    status: record.status,
    created_at: record.createdAt,
    approved_at: record.approvedAt,
    rejected_at: record.rejectedAt,
    last_login_at: record.lastLoginAt,
  };
}

export const ensureAdmin = mutation({
  args: {
    serviceSecret: v.string(),
    email: v.string(),
    passwordHash: v.string(),
    passwordSalt: v.string(),
    fullName: v.string(),
    company: v.string(),
    purpose: v.string(),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const email = args.email.toLowerCase().trim();
    const existing = await ctx.db.query("portalUsers").withIndex("by_email", (q) => q.eq("email", email)).unique();
    if (existing !== null) {
      await ctx.db.patch(existing._id, {
        role: "admin",
        status: "approved",
        passwordHash: args.passwordHash,
        passwordSalt: args.passwordSalt,
        approvedAt: existing.approvedAt ?? args.now,
      });
      const updated = await ctx.db.get(existing._id);
      if (updated === null) throw new Error("Admin user could not be read back");
      return publicUser(updated);
    }
    const id = await ctx.db.insert("portalUsers", {
      email,
      fullName: args.fullName,
      company: args.company,
      purpose: args.purpose,
      role: "admin",
      status: "approved",
      passwordHash: args.passwordHash,
      passwordSalt: args.passwordSalt,
      createdAt: args.now,
      approvedAt: args.now,
      approvedBy: null,
      rejectedAt: null,
      lastLoginAt: null,
      resetTokenHash: null,
      resetTokenExpiresAt: null,
    });
    const record = await ctx.db.get(id);
    if (record === null) throw new Error("Admin user could not be read back");
    return publicUser(record);
  },
});

export const register = mutation({
  args: {
    serviceSecret: v.string(),
    email: v.string(),
    passwordHash: v.string(),
    passwordSalt: v.string(),
    fullName: v.string(),
    company: v.string(),
    purpose: v.string(),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const email = args.email.toLowerCase().trim();
    const existing = await ctx.db.query("portalUsers").withIndex("by_email", (q) => q.eq("email", email)).unique();
    if (existing !== null) {
      throw new Error("An account with this email already exists");
    }
    const id = await ctx.db.insert("portalUsers", {
      email,
      fullName: args.fullName,
      company: args.company,
      purpose: args.purpose,
      role: "user",
      status: "pending",
      passwordHash: args.passwordHash,
      passwordSalt: args.passwordSalt,
      createdAt: args.now,
      approvedAt: null,
      approvedBy: null,
      rejectedAt: null,
      lastLoginAt: null,
      resetTokenHash: null,
      resetTokenExpiresAt: null,
    });
    const record = await ctx.db.get(id);
    if (record === null) throw new Error("User could not be read back");
    return publicUser(record);
  },
});

export const getByEmail = query({
  args: {
    serviceSecret: v.string(),
    email: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const record = await ctx.db.query("portalUsers").withIndex("by_email", (q) => q.eq("email", args.email.toLowerCase().trim())).unique();
    if (record === null) return null;
    return {
      ...publicUser(record),
      password_hash: record.passwordHash,
      password_salt: record.passwordSalt,
    };
  },
});

export const list = query({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const records = await ctx.db.query("portalUsers").order("desc").take(200);
    return records.map(publicUser);
  },
});

export const listPending = query({
  args: {
    serviceSecret: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const records = await ctx.db.query("portalUsers").withIndex("by_status", (q) => q.eq("status", "pending")).order("desc").take(100);
    return records.map(publicUser);
  },
});

export const approve = mutation({
  args: {
    serviceSecret: v.string(),
    id: v.id("portalUsers"),
    adminId: v.id("portalUsers"),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    await ctx.db.patch(args.id, {
      status: "approved",
      approvedAt: args.now,
      approvedBy: args.adminId,
      rejectedAt: null,
    });
    const record = await ctx.db.get(args.id);
    if (record === null) throw new Error("User was not found");
    return publicUser(record);
  },
});

export const reject = mutation({
  args: {
    serviceSecret: v.string(),
    id: v.id("portalUsers"),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    await ctx.db.patch(args.id, {
      status: "rejected",
      rejectedAt: args.now,
    });
    const record = await ctx.db.get(args.id);
    if (record === null) throw new Error("User was not found");
    return publicUser(record);
  },
});

export const createSession = mutation({
  args: {
    serviceSecret: v.string(),
    userId: v.id("portalUsers"),
    tokenHash: v.string(),
    createdAt: v.string(),
    expiresAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    await ctx.db.insert("portalSessions", {
      userId: args.userId,
      tokenHash: args.tokenHash,
      createdAt: args.createdAt,
      expiresAt: args.expiresAt,
      revokedAt: null,
      lastSeenAt: args.createdAt,
    });
    await ctx.db.patch(args.userId, { lastLoginAt: args.createdAt });
    return { ok: true };
  },
});

export const authenticateSession = mutation({
  args: {
    serviceSecret: v.string(),
    tokenHash: v.string(),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const session = await ctx.db.query("portalSessions").withIndex("by_token_hash", (q) => q.eq("tokenHash", args.tokenHash)).unique();
    if (session === null || session.revokedAt !== null || session.expiresAt <= args.now) return null;
    const user = await ctx.db.get(session.userId);
    if (user === null || user.status !== "approved") return null;
    await ctx.db.patch(session._id, { lastSeenAt: args.now });
    return publicUser(user);
  },
});

export const revokeSession = mutation({
  args: {
    serviceSecret: v.string(),
    tokenHash: v.string(),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const session = await ctx.db.query("portalSessions").withIndex("by_token_hash", (q) => q.eq("tokenHash", args.tokenHash)).unique();
    if (session !== null) {
      await ctx.db.patch(session._id, { revokedAt: args.now });
    }
    return { ok: true };
  },
});

export const setResetToken = mutation({
  args: {
    serviceSecret: v.string(),
    email: v.string(),
    resetTokenHash: v.string(),
    resetTokenExpiresAt: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const user = await ctx.db.query("portalUsers").withIndex("by_email", (q) => q.eq("email", args.email.toLowerCase().trim())).unique();
    if (user === null) return { ok: true, found: false };
    await ctx.db.patch(user._id, {
      resetTokenHash: args.resetTokenHash,
      resetTokenExpiresAt: args.resetTokenExpiresAt,
    });
    return { ok: true, found: true };
  },
});

export const resetPassword = mutation({
  args: {
    serviceSecret: v.string(),
    resetTokenHash: v.string(),
    passwordHash: v.string(),
    passwordSalt: v.string(),
    now: v.string(),
  },
  handler: async (ctx, args) => {
    requireServiceSecret(args.serviceSecret);
    const users = await ctx.db.query("portalUsers").take(500);
    const user = users.find((record) => record.resetTokenHash === args.resetTokenHash);
    if (!user || !user.resetTokenExpiresAt || user.resetTokenExpiresAt <= args.now) {
      throw new Error("Reset token is invalid or expired");
    }
    await ctx.db.patch(user._id, {
      passwordHash: args.passwordHash,
      passwordSalt: args.passwordSalt,
      resetTokenHash: null,
      resetTokenExpiresAt: null,
    });
    const updated = await ctx.db.get(user._id);
    if (updated === null) throw new Error("User was not found");
    return publicUser(updated);
  },
});
