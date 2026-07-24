import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";

export default defineSchema({
  apiKeys: defineTable({
    name: v.string(),
    keyHash: v.string(),
    keyPrefix: v.string(),
    enabled: v.boolean(),
    createdAt: v.string(),
    lastUsedAt: v.union(v.string(), v.null()),
    disabledAt: v.union(v.string(), v.null()),
    totalCalls: v.optional(v.number()),
    successfulCalls: v.optional(v.number()),
    failedCalls: v.optional(v.number()),
  })
    .index("by_key_hash", ["keyHash"])
    .index("by_enabled", ["enabled"]),

  usageEvents: defineTable({
    apiKeyId: v.id("apiKeys"),
    keyPrefix: v.string(),
    eventType: v.union(v.literal("extract"), v.literal("auth_failed")),
    ok: v.boolean(),
    sourceUrl: v.union(v.string(), v.null()),
    pageCount: v.union(v.number(), v.null()),
    imageCount: v.union(v.number(), v.null()),
    characters: v.union(v.number(), v.null()),
    error: v.union(v.string(), v.null()),
    createdAt: v.string(),
  })
    .index("by_api_key_id_and_created_at", ["apiKeyId", "createdAt"])
    .index("by_created_at", ["createdAt"]),

  serviceConfig: defineTable({
    slug: v.string(),
    maxPdfMb: v.number(),
    requestTimeoutSeconds: v.number(),
    rateLimitPerMinute: v.number(),
    maxConcurrentJobs: v.number(),
    enableOcr: v.boolean(),
    updatedAt: v.string(),
  }).index("by_slug", ["slug"]),

  portalUsers: defineTable({
    email: v.string(),
    fullName: v.string(),
    company: v.string(),
    purpose: v.string(),
    role: v.union(v.literal("admin"), v.literal("user")),
    status: v.union(v.literal("pending"), v.literal("approved"), v.literal("rejected")),
    passwordHash: v.string(),
    passwordSalt: v.string(),
    createdAt: v.string(),
    approvedAt: v.union(v.string(), v.null()),
    approvedBy: v.union(v.id("portalUsers"), v.null()),
    rejectedAt: v.union(v.string(), v.null()),
    lastLoginAt: v.union(v.string(), v.null()),
    resetTokenHash: v.union(v.string(), v.null()),
    resetTokenExpiresAt: v.union(v.string(), v.null()),
  })
    .index("by_email", ["email"])
    .index("by_status", ["status"]),

  portalSessions: defineTable({
    userId: v.id("portalUsers"),
    tokenHash: v.string(),
    createdAt: v.string(),
    expiresAt: v.string(),
    revokedAt: v.union(v.string(), v.null()),
    lastSeenAt: v.string(),
  })
    .index("by_token_hash", ["tokenHash"])
    .index("by_user_id", ["userId"]),
});
