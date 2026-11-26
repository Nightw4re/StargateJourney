package net.povstalec.sgjourney.common.sgjourney;

/** Neighbour and random-roll comparisons shared with SGJourneyWeatheringBlock. */
public final class CopperWeatheringRules
{
    public static boolean younger(int otherAge, int age) { return otherAge < age; }
    public static boolean older(int otherAge, int age) { return otherAge > age; }
    public static boolean passes(float roll, float chance) { return roll < chance; }

    public static float chance(int older, int sameAge, float chanceModifier)
    {
        float modifier = (float)(older + 1) / (float)(older + sameAge + 1);
        return modifier * modifier * chanceModifier;
    }
}
